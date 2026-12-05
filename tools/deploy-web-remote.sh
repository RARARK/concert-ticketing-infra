#!/bin/bash
# deploy-web.sh가 web VM에서 실행하는 부분 (ssh ... 'sudo bash -s -- <명령>' < 이 파일).
#
#   info                          실행 중 앱 이미지와 app.env의 버전·플래그 줄 (비밀번호 줄은 출력하지 않음)
#   recreate <이미지> [KEY=VAL…]  app.env 값을 바꾸고 이미지를 받은 뒤 앱 컨테이너를 다시 만든다 → 로컬 /healthz 200
#                                 KEY=VAL 중 DB_HOST=<IPv4>는 app.env에 그대로 쓰지 않고 DATABASE_URL의 호스트 부분만 바꾼다
#                                 (5B 결정 5: DB 승격 뒤 앱 전환. 비밀번호는 명령줄·출력에 나오지 않는다)
#                                 → HAProxy가 local 서버를 UP으로 봄 → HAProxy 경유 응답의 version·node 확인
#
# drain (2026-12-03 결정, s2-deploy-1에서 교체 중 실패 1건·1~1.6초 지연 → 개선):
#   HAProxy 런타임 소켓이 있으면 교체 전에 be_app/local을 drain으로 빼서 새 요청을 backup(다른 web 앱)으로 보내고,
#   처리 중 요청이 끝나길 기다린 뒤(최대 5초, timeout server 3초) 교체한다. 새 앱의 /healthz가 200이면 ready로 되돌린다.
#   backup이 UP이 아니면 교체하지 않는다 (drain하면 이 web이 응답할 곳이 없음).
#   교체가 실패하면 drain을 유지한다 (그 web의 요청은 backup이 받는다). 되돌리기(이전 이미지로 recreate)가 성공하면 ready가 된다.
#   소켓이 없는 web(이 변경 전 cloud-init으로 만든 VM)은 drain 없이 이전 방식으로 교체한다 (출력 drain=no).
#   로컬 시험(2026-12-03, haproxy:3.4.9 + 더미 백엔드 2개, 0.2초 간격 요청): drain → rm·run → ready 동안 실패 0건,
#   교체 간격이 fall 판정보다 짧으면 상태가 DOWN을 거치지 않고 DRAIN으로 남는다 → ready는 로컬 healthz 기준으로 건다
#
# docker run 옵션은 terraform/modules/cloudinit/scripts/web.sh.tftpl과 같아야 한다 (바꾸면 둘 다 고친다).
# app.env에는 비밀번호가 있으므로 set -x를 쓰지 않고 파일 내용을 출력하지 않는다.
set -u
cmd="${1:?info|recreate}"
shift
env_file=/etc/concert/app.env
app_port=8000
haproxy_port=8080
flag_re='^(APP_VERSION|LOCK_MODE|CACHE_ENABLED|QUEUE_ENABLED|WEB_WORKERS|PAYMENT_FAIL_RATE|PAYMENT_DELAY_MS|HOLD_TTL_SECONDS|QUEUE_CAPACITY|QUEUE_RATE_PER_SEC|QUEUE_SESSION_SECONDS|QUEUE_POLL_SECONDS|REDIS_MASTER_CHECK_SECONDS)='
# info에만 보이는 줄 (비밀번호 없음): Sentinel 주소·마스터 이름. REDIS_SENTINEL_PASSWORD는 이 정규식에 걸리지 않는다
info_re='^(REDIS_SENTINELS|REDIS_SENTINEL_MASTER)='
ip_re='^[0-9]{1,3}(\.[0-9]{1,3}){3}$'
# web.sh.tftpl의 마운트(/var/lib/haproxy-admin → 컨테이너 /var/run/haproxy)와 haproxy.cfg의 stats socket과 같아야 한다
hap_sock=/var/lib/haproxy-admin/admin.sock

now_ms() { date +%s%3N; }

run_app() {
  docker run -d --name app --restart unless-stopped --network host \
    --read-only --tmpfs /tmp \
    --env-file "$env_file" \
    "$1" > /dev/null
}

set_env() {
  local k="$1" v="$2"
  if grep -q "^$k=" "$env_file"; then
    sed -i "s|^$k=.*|$k=$v|" "$env_file"
  else
    echo "$k=$v" >> "$env_file"
  fi
}

# DATABASE_URL=postgresql://<사용자>:<비밀번호>@<호스트>:5432/<DB> 의 호스트만 바꾼다. 바꾼 뒤 호스트를 다시 읽어 확인
set_db_host() {
  local ip="$1"
  grep -qE '^DATABASE_URL=postgresql://[^@/]+@[0-9.]+:5432/' "$env_file" || return 1
  sed -i -E "s#^(DATABASE_URL=postgresql://[^@/]+@)[0-9.]+(:5432/)#\1$ip\2#" "$env_file"
  [ "$(db_host)" = "$ip" ]
}
db_host() { sed -n -E 's#^DATABASE_URL=postgresql://[^@/]+@([0-9.]+):5432/.*#\1#p' "$env_file"; }

wait_healthz() {
  for _ in $(seq 1 60); do
    curl -fsS -o /dev/null -m 2 "http://127.0.0.1:$app_port/healthz" && return 0
    sleep 0.5
  done
  return 1
}

# HAProxy 지표(사설 IP:8405)에서 be_app의 local 서버가 UP인지 (inter 2s rise 2 → 최대 약 4~6초)
wait_haproxy_up() {
  local ip
  ip=$(awk '/bind .*:8405/ { split($2, a, ":"); print a[1] }' /etc/haproxy/haproxy.cfg)
  [ -n "$ip" ] || return 1
  for _ in $(seq 1 40); do
    curl -s -m 2 "http://$ip:8405/metrics" \
      | grep -q '^haproxy_server_status{proxy="be_app",server="local",state="UP"} 1' && return 0
    sleep 0.5
  done
  return 1
}

# HAProxy 런타임 API 명령 한 줄 (호스트 python3, Ubuntu 클라우드 이미지 기본 포함. 패키지를 더 설치하지 않는다)
hap() {
  python3 - "$hap_sock" "$1" << 'PY'
import socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(3)
s.connect(sys.argv[1])
s.sendall((sys.argv[2] + "\n").encode())
out = b""
while True:
    d = s.recv(65536)
    if not d:
        break
    out += d
sys.stdout.write(out.decode())
PY
}

# be_app의 서버 하나에 대한 show stat 값: hap_stat <local|backup> <status|scur>  (CSV 5열 scur, 18열 status)
hap_stat() {
  local col
  case "$2" in scur) col=5 ;; status) col=18 ;; *) return 1 ;; esac
  hap "show stat" | awk -F, -v s="$1" -v c="$col" '$1 == "be_app" && $2 == s { print $c }'
}

# 처리 중 요청(scur)이 0이 될 때까지 (최대 5초)
wait_local_idle() {
  for _ in $(seq 1 20); do
    [ "$(hap_stat local scur)" = "0" ] && return 0
    sleep 0.25
  done
  return 1
}

# HAProxy를 거친 응답 (프론트를 켠 구성은 /api/version, 아니면 /)
via_haproxy() {
  local p b
  for p in /api/version /; do
    b=$(curl -fsS -m 2 "http://127.0.0.1:$haproxy_port$p" 2> /dev/null) || continue
    case "$b" in *'"version"'*) echo "$b"; return 0 ;; esac
  done
  return 1
}

case "$cmd" in
  info)
    echo "image=$(docker inspect app --format '{{.Config.Image}}' 2> /dev/null || echo none)"
    echo "state=$(docker inspect app --format '{{.State.Status}}' 2> /dev/null || echo none)"
    grep -E "$flag_re" "$env_file"
    echo "DB_HOST=$(db_host)"
    grep -E "$info_re" "$env_file" || echo "REDIS_SENTINELS=(없음: REDIS_URL 직접 연결)"
    if [ -S "$hap_sock" ]; then
      echo "drain=yes local=$(hap_stat local status) backup=$(hap_stat backup status)"
    else
      echo "drain=no (런타임 소켓 없음)"
    fi
    ;;
  recreate)
    image="${1:?이미지}"
    shift
    for kv in "$@"; do
      if [[ "$kv" == DB_HOST=* ]]; then
        [[ "${kv#*=}" =~ $ip_re ]] || { echo "DB_HOST는 IPv4: ${kv#*=}"; exit 2; }
        set_db_host "${kv#*=}" || { echo "FAIL DATABASE_URL 형식이 예상과 달라 DB 호스트를 바꾸지 않음"; exit 1; }
        continue
      fi
      [[ "$kv" =~ $flag_re ]] || { echo "허용하지 않는 키: ${kv%%=*}"; exit 2; }
      set_env "${kv%%=*}" "${kv#*=}"
    done
    want_version=$(sed -n 's/^APP_VERSION=//p' "$env_file")
    t_pull=$(now_ms)
    docker pull -q "$image" > /dev/null || { echo "FAIL pull"; exit 1; }
    t_pulled=$(now_ms)
    drain=no idle_ms=0
    if [ -S "$hap_sock" ]; then
      drain=yes
      b=$(hap_stat backup status)
      [ "$b" = "UP" ] || { echo "FAIL backup이 UP이 아님($b): drain하면 응답할 곳이 없어 교체하지 않음"; exit 1; }
      hap "set server be_app/local state drain" > /dev/null
      ti=$(now_ms)
      wait_local_idle || echo "경고: 5초 안에 처리 중 요청이 0이 되지 않음 (그대로 교체)" >&2
      idle_ms=$(($(now_ms) - ti))
    fi
    t0=$(now_ms)
    docker rm -f app > /dev/null 2>&1
    run_app "$image" || { echo "FAIL docker run (drain=$drain 유지)"; exit 1; }
    wait_healthz || { echo "FAIL healthz (drain=$drain 유지)"; exit 1; }
    t1=$(now_ms)
    [ "$drain" = yes ] && hap "set server be_app/local state ready" > /dev/null
    wait_haproxy_up || { echo "FAIL haproxy local UP"; exit 1; }
    t2=$(now_ms)
    body=$(via_haproxy) || { echo "FAIL via haproxy"; exit 1; }
    case "$body" in
      *"\"version\":\"$want_version\""*) ;;
      *) echo "FAIL version (기대 $want_version): $body"; exit 1 ;;
    esac
    case "$body" in
      *"\"node\":\"$(hostname)\""*) ;;
      *) echo "FAIL node (local이 아닌 backup이 응답): $body"; exit 1 ;;
    esac
    echo "OK drain=$drain idle_wait_ms=$idle_ms pull_ms=$((t_pulled - t_pull)) rm_to_healthz_ms=$((t1 - t0)) rm_to_haproxy_up_ms=$((t2 - t0))"
    ;;
  *)
    echo "알 수 없는 명령: $cmd"
    exit 2
    ;;
esac
