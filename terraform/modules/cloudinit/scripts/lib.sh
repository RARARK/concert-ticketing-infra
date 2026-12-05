# shellcheck shell=bash
# 프로비저닝 공통 함수. 각 역할의 provision.sh가 source한다.
# 비밀번호가 들어간 파일을 다루므로 set -x를 쓰지 않는다 (지시서 2-7).

TS_FILE=/var/lib/provision-timestamps

# 시각 기록: "<단계> <epoch초.밀리초> <ISO 8601>"
ts() { echo "$1 $(date +%s.%3N) $(date --iso-8601=seconds)" >> "$TS_FILE"; }

# fail <실패 단계> [남은 단계...]: 실패와 건너뛴 단계를 기록하고 종료 코드 1
# (runcmd 실패 → cloud-init status: error)
fail() {
  local step="$1"
  shift
  ts "${step}_failed"
  for s in "$@"; do ts "${s}_skipped"; done
  exit 1
}

# 호스트 방화벽: 기본 deny incoming. /etc/provision/ufw.rules 한 줄 = "<포트> <프로토콜> <출발지 CIDR>"
# Docker 컨테이너는 host 네트워크로 실행하므로 이 규칙(INPUT 체인)이 그대로 적용된다 (지시서 2-3).
setup_ufw() {
  command -v ufw > /dev/null || return 1
  ufw default deny incoming > /dev/null || return 1
  ufw default allow outgoing > /dev/null || return 1
  local port proto from
  while read -r port proto from; do
    case "$port" in '' | '#'*) continue ;; esac
    ufw allow proto "$proto" from "$from" to any port "$port" > /dev/null || return 1
  done < /etc/provision/ufw.rules
  if [ -f /etc/provision/metadata-block ]; then
    block_metadata || return 1
  fi
  ufw --force enable > /dev/null || return 1
  if [ -f /etc/provision/metadata-block ]; then
    iptables -S ufw-before-output | grep -q -- '-m owner ! --uid-owner 0' || { echo "metadata: 차단 규칙이 적용되지 않음" >&2; return 1; }
  fi
  ufw status numbered
}

# user_data 노출 완화 (S1 지시서 6-2, 2026-12-05 web-2에서 손으로 시험).
# user_data에는 비밀번호가 들어 있고, 가상 라우터 메타데이터(http://<게이트웨이>/latest/user-data)는 인증이 없어
# VM 안의 아무 프로세스나(Docker host network의 비루트 앱 컨테이너 포함) 읽었다 (5B: HTTP 200).
# ufw before.rules의 ufw-before-output에 owner match 규칙을 넣어 root가 아닌 프로세스의 가상 라우터 80(메타데이터)·
# 8080(비밀번호 서버) 접속을 거부한다. root(cloud-init)는 그대로 읽는다. ufw가 부팅마다 이 파일을 읽어 규칙이 유지된다.
# DNS(53)·외부 접속(목적지가 게이트웨이가 아님)은 영향 없음. 시험 결과: 앱(UID 10001)·ubuntu 거부, root 200, healthz 정상.
# 가상 라우터 = 기본 게이트웨이. DHCP 리스의 서버 주소가 있으면 같아야 한다 (다르면 어느 쪽을 막을지 몰라 실패).
block_metadata() {
  local gw srv rule f=/etc/ufw/before.rules
  gw=$(ip -4 route show default | awk '{ for (i = 1; i < NF; i++) if ($i == "via") { print $(i + 1); exit } }')
  [[ "$gw" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "metadata: 기본 게이트웨이를 찾지 못함" >&2; return 1; }
  srv=$(sed -n 's/^SERVER_ADDRESS=//p' /run/systemd/netif/leases/* 2> /dev/null | head -1)
  if [ -n "$srv" ] && [ "$srv" != "$gw" ]; then
    echo "metadata: 게이트웨이 $gw 와 DHCP 서버 $srv 가 다름" >&2
    return 1
  fi
  rule="-A ufw-before-output -d $gw/32 -p tcp -m multiport --dports 80,8080 -m owner ! --uid-owner 0 -j REJECT --reject-with tcp-reset"
  if ! grep -qxF -- "$rule" "$f"; then
    # *filter 섹션의 마지막 COMMIT 앞에 넣는다 (before.rules는 *filter 하나)
    awk -v r="$rule" '{ l[NR] = $0 } $0 == "COMMIT" { last = NR }
      END { if (!last) exit 1; for (i = 1; i <= NR; i++) { if (i == last) print r; print l[i] } }' "$f" > "$f.new" || return 1
    cp -p "$f" "$f.orig" && cat "$f.new" > "$f" && rm -f "$f.new" || return 1
  fi
  echo "metadata: $gw tcp 80·8080 비root 거부 (ufw before.rules)"
}

# 외부 접속 대기: 5초 간격, 최대 10분. HTTP 응답이 오기만 하면 된다 (상태 코드 무관)
wait_egress() {
  local url="$1" deadline=$(($(date +%s) + 600))
  until curl -sS -o /dev/null -m 10 "$url"; do
    [ "$(date +%s)" -ge "$deadline" ] && return 1
    sleep 5
  done
}

# 패키지 설치: 목록 갱신 → 다운로드 → 설치를 나눠 기록한다 (미러 효과를 1단계와 구간별로 비교)
apt_install() {
  export DEBIAN_FRONTEND=noninteractive
  local o=(-o Acquire::Retries=3 -o DPkg::Lock::Timeout=300)
  apt-get "${o[@]}" update || return 1
  ts apt_update_done
  apt-get "${o[@]}" install -y --no-install-recommends --download-only "$@" || return 1
  ts apt_download_done
  apt-get "${o[@]}" install -y --no-install-recommends "$@" || return 1
  ts apt_install_done
}

# 이미지 pull: 각 이미지 최대 3회 시도
pull_images() {
  local img
  for img in "$@"; do
    for _ in 1 2 3; do
      docker pull -q "$img" && continue 2
      sleep 5
    done
    return 1
  done
}

# HTTP 200 대기: wait_http <URL> <최대 초>
wait_http() {
  local url="$1" max="$2"
  for _ in $(seq 1 "$max"); do
    curl -fsS -o /dev/null -m 2 "$url" && return 0
    sleep 1
  done
  return 1
}

# Redis Sentinel (5B 지시서 4-1): redis-sentinel 패키지 설치 뒤 호출한다. setup_sentinel <사설 IP> <포트>
# /etc/provision/sentinel.conf(비밀번호 포함)를 /etc/redis/sentinel.conf로 옮긴다. Sentinel이 실행 중에 이 파일을
# 다시 쓰므로 redis 소유(0640)여야 한다. 패키지 기본 설정을 덮어쓰므로 패키지 설치 뒤에 둔다 (dpkg conffile 질문 방지)
setup_sentinel() {
  local ip="$1" port="$2"
  install -o redis -g redis -m 0640 /etc/provision/sentinel.conf /etc/redis/sentinel.conf || return 1
  shred -u /etc/provision/sentinel.conf 2> /dev/null || rm -f /etc/provision/sentinel.conf
  systemctl enable redis-sentinel > /dev/null 2>&1
  systemctl restart redis-sentinel || return 1
  # 인증 없이 PING하면 NOAUTH 오류가 와야 정상 (비밀번호를 명령줄에 쓰지 않고 기동·인증 설정만 확인)
  for _ in $(seq 1 30); do
    redis-cli -h "$ip" -p "$port" ping 2>&1 | grep -q NOAUTH && return 0
    sleep 1
  done
  return 1
}
