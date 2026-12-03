#!/bin/bash
# deploy-web.sh가 web VM에서 실행하는 부분 (ssh ... 'sudo bash -s -- <명령>' < 이 파일).
#
#   info                          실행 중 앱 이미지와 app.env의 버전·플래그 줄 (비밀번호 줄은 출력하지 않음)
#   recreate <이미지> [KEY=VAL…]  app.env 값을 바꾸고 이미지를 받은 뒤 앱 컨테이너를 다시 만든다 → 로컬 /healthz 200
#                                 → HAProxy가 local 서버를 UP으로 봄 → HAProxy 경유 응답의 version·node 확인
#
# docker run 옵션은 terraform/modules/cloudinit/scripts/web.sh.tftpl과 같아야 한다 (바꾸면 둘 다 고친다).
# app.env에는 비밀번호가 있으므로 set -x를 쓰지 않고 파일 내용을 출력하지 않는다.
set -u
cmd="${1:?info|recreate}"
shift
env_file=/etc/concert/app.env
app_port=8000
haproxy_port=8080
flag_re='^(APP_VERSION|LOCK_MODE|CACHE_ENABLED|QUEUE_ENABLED|WEB_WORKERS)='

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
    ;;
  recreate)
    image="${1:?이미지}"
    shift
    for kv in "$@"; do
      [[ "$kv" =~ $flag_re ]] || { echo "허용하지 않는 키: ${kv%%=*}"; exit 2; }
      set_env "${kv%%=*}" "${kv#*=}"
    done
    want_version=$(sed -n 's/^APP_VERSION=//p' "$env_file")
    t_pull=$(now_ms)
    docker pull -q "$image" > /dev/null || { echo "FAIL pull"; exit 1; }
    t0=$(now_ms)
    docker rm -f app > /dev/null 2>&1
    run_app "$image" || { echo "FAIL docker run"; exit 1; }
    wait_healthz || { echo "FAIL healthz"; exit 1; }
    t1=$(now_ms)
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
    echo "OK pull_ms=$((t0 - t_pull)) rm_to_healthz_ms=$((t1 - t0)) rm_to_haproxy_up_ms=$((t2 - t0))"
    ;;
  *)
    echo "알 수 없는 명령: $cmd"
    exit 2
    ;;
esac
