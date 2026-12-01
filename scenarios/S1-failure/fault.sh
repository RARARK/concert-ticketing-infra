#!/usr/bin/env bash
# S1 장애 주입·복구 (web VM에서 실행). 명령 시작·종료 시각(epoch ms)을 기록한다.
#
# 사용: sudo ./fault.sh <stop|start|pause|unpause> [컨테이너=spike-web]
# 기록: /var/lib/spike-fault-log  (형식: <동작> <시작ms> <종료ms> <종료코드>)
#       같은 줄을 표준 출력에도 낸다.
set -u

action="${1:?stop|start|pause|unpause 중 하나}"
container="${2:-spike-web}"
log=/var/lib/spike-fault-log

case "$action" in
  stop|start|pause|unpause) ;;
  *) echo "알 수 없는 동작: $action" >&2; exit 2 ;;
esac

t0=$(date +%s%3N)
docker "$action" "$container" > /dev/null
rc=$?
t1=$(date +%s%3N)

line="$action $t0 $t1 $rc"
echo "$line" | tee -a "$log"
exit "$rc"
