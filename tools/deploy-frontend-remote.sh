#!/usr/bin/env bash
# web VM 안에서 실행: 프론트 컨테이너만 새 이미지로 교체 (2026-12-07, 대기열 화면 추가 0.2.0 반영용).
# 사용 (Windows Git Bash, ct_load 뒤, web 한 대씩):
#   ct_ssh web-1 'sudo bash -s -- ghcr.io/rarark/concert-ticketing-frontend:<태그>' < tools/deploy-frontend-remote.sh
# 앱 교체(deploy-web-remote.sh)와 같은 순서: be_front/local을 drain → 교체 → 로컬 200 → ready.
# drain 동안 이 web의 화면 요청은 HAProxy backup(다른 web의 프론트)이 받는다. backup이 UP이 아니면 교체하지 않는다.
# 실행 옵션은 cloud-init(web.sh.tftpl)과 같다: host 네트워크, --read-only --tmpfs /tmp, 이미지 기본 비루트(UID 101).
set -euo pipefail

img="${1:?프론트 이미지 (ghcr.io/…/concert-ticketing-frontend:태그)}"
[[ "$img" =~ ^ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+:[A-Za-z0-9_.-]+$ ]] && [[ "$img" != *:latest ]] || { echo "FAIL 이미지 형식"; exit 1; }
front_port=8081
hap_sock=/var/lib/haproxy-admin/admin.sock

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
front_stat() { hap "show stat" | awk -F, -v s="$1" '$1 == "be_front" && $2 == s { print $18 }'; }

[ -S "$hap_sock" ] || { echo "FAIL HAProxy 런타임 소켓 없음"; exit 1; }
docker pull -q "$img" > /dev/null
b=$(front_stat backup)
[ "$b" = "UP" ] || { echo "FAIL be_front backup이 UP이 아님($b): 교체하지 않음"; exit 1; }

hap "set server be_front/local state drain" > /dev/null
sleep 2
docker rm -f frontend > /dev/null 2>&1 || true
docker run -d --name frontend --restart unless-stopped --network host \
  --read-only --tmpfs /tmp \
  "$img" > /dev/null
ok=0
for _ in $(seq 1 30); do
  if curl -fsS -o /dev/null -m 2 "http://127.0.0.1:$front_port/"; then ok=1; break; fi
  sleep 1
done
[ "$ok" = 1 ] || { echo "FAIL 새 프론트가 응답하지 않음 (drain 유지: 요청은 backup이 받는다)"; exit 1; }
hap "set server be_front/local state ready" > /dev/null
sleep 3
echo "OK frontend=$(docker inspect -f '{{.Config.Image}}' frontend) local=$(front_stat local) backup=$(front_stat backup)"
