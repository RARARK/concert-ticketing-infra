#!/usr/bin/env bash
# S1 장애 주입·복구 (web VM에서 실행). 명령 시작·종료 시각(epoch ms)을 기록한다.
#
# 사용: sudo ./fault.sh <stop|start|pause|unpause|netdrop|netrestore> [컨테이너=app] [netdrop 포트=8080]
#   2단계: 컨테이너 app(앱)·haproxy, netdrop 기본 포트 8080(가상 라우터 LB → HAProxy). 1단계 Spike는 spike-web·80
# 기록: /var/lib/fault-log  (형식: <동작> <시작ms> <종료ms> <종료코드>)
#       같은 줄을 표준 출력에도 낸다.
#
# netdrop: 들어오는 TCP <포트>를 응답 없이 버린다 (CloudStack·Docker가 모르는 무응답 장애. 연결 거부 RST도 없음).
#   Docker 게시 포트는 nat PREROUTING에서 DNAT되어 INPUT 체인을 지나지 않으므로 INPUT 규칙은 효과가 없다.
#   DNAT보다 먼저 처리되는 raw PREROUTING에 넣는다. 주석(ct-netdrop)으로 표시해 netrestore가 그 규칙만 지운다.
#   2단계는 host 네트워크(DNAT 없음)라 INPUT에서도 되지만, 같은 방법을 유지해 1단계와 비교한다.
set -u

action="${1:?stop|start|pause|unpause|netdrop|netrestore 중 하나}"
container="${2:-app}"
port="${3:-8080}"
log=/var/lib/fault-log
case "$port" in *[!0-9]* | '') echo "포트가 숫자가 아님: $port" >&2; exit 2 ;; esac
rule=(PREROUTING -p tcp --dport "$port" -m comment --comment ct-netdrop -j DROP)

case "$action" in
  stop|start|pause|unpause|netdrop|netrestore) ;;
  *) echo "알 수 없는 동작: $action" >&2; exit 2 ;;
esac

t0=$(date +%s%3N)
case "$action" in
  netdrop) iptables -t raw -C "${rule[@]}" 2>/dev/null || iptables -t raw -I "${rule[@]}" ;;
  netrestore) rc=0; while iptables -t raw -C "${rule[@]}" 2>/dev/null; do iptables -t raw -D "${rule[@]}" || { rc=1; break; }; done; (exit $rc) ;;
  *) docker "$action" "$container" > /dev/null ;;
esac
rc=$?
t1=$(date +%s%3N)

line="$action $t0 $t1 $rc"
echo "$line" | tee -a "$log"
exit "$rc"
