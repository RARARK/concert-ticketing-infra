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
  ufw --force enable > /dev/null || return 1
  ufw status numbered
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
