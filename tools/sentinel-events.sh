#!/usr/bin/env bash
# Sentinel 로그의 판정·전환 이벤트를 세 Sentinel(redis-1·redis-2·web-1)에서 모아 시각순 표로 만든다.
# S1 Redis 장애의 판정 시간을 probe가 아니라 Sentinel 로그 시각으로 재기 위한 도구 (S1 지시서 3-1, 웹 검토 5-1).
# Windows Git Bash에서 실행한다. 읽기만 하고 바꾸는 것은 없다.
#
# 사용: tools/sentinel-events.sh [--since <epoch ms>] [--until <epoch ms>] [--inject <epoch ms>] [--name <결과 이름>]
#   --since/--until  이 구간의 이벤트만 (기본: 전부)
#   --inject         장애 주입 시각. 주면 각 이벤트에 "+주입 후 ms"를 붙이고 요약(첫 +sdown·+odown·+switch-master)을 낸다
#   --name           tools/results/stage6/<이름>.sentinel.csv 로도 저장 (gitignore)
#
# 이벤트: +sdown -sdown +odown -odown +new-epoch +try-failover +vote-for-leader +elected-leader +failover-state-*
#         +selected-slave +promoted-slave +switch-master +convert-to-slave +slave +failover-end -failover-abort-* +tilt -tilt +reboot
# 로그 시각은 VM 현지 시간(ms)이다. VM마다 `date +%z`를 함께 받아 epoch ms로 바꾼다. VM 시계와 PC 시계 차이는 따로 기록한다
# (S1 지시서 3-1). 출력에는 사설 IP·포트만 있고 비밀번호는 없다 (로그에 비밀번호가 쓰이지 않음).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"

since="" until="" inject="" name=""
while [ $# -gt 0 ]; do
  case "$1" in
    --since) since="${2:?}"; shift 2 ;;
    --until) until="${2:?}"; shift 2 ;;
    --inject) inject="${2:?}"; shift 2 ;;
    --name) name="${2:?}"; shift 2 ;;
    *) echo "알 수 없는 인자: $1" >&2; exit 2 ;;
  esac
done
for v in "$since" "$until" "$inject"; do
  [ -z "$v" ] || [[ "$v" =~ ^[0-9]{13}$ ]] || { echo "시각은 epoch ms(13자리)" >&2; exit 2; }
done
[ -z "$name" ] || [[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "이름은 영문·숫자·._-" >&2; exit 2; }
ct_load

# VM 쪽: 시간대와 이벤트 줄만 (회전된 .1 파일 포함, 오래된 것부터)
IFS= read -r -d '' remote << 'R' || true
echo "TZ $(date +%z)"
for f in /var/log/redis/redis-sentinel.log.1 /var/log/redis/redis-sentinel.log; do
  [ -f "$f" ] && grep -E ' [#*.-] [+-][a-z]' "$f"
done
exit 0
R

raw=$(mktemp)
trap 'rm -f "$raw"' EXIT
for vm in redis-1 redis-2 web-1; do
  if [ -z "${CT_PORT[$vm]:-}" ]; then echo "VM $vm 없음" >> "$raw"; continue; fi
  if out=$(ct_ssh "$vm" 'sudo bash -s' <<< "$remote" 2> /dev/null | tr -d '\r'); then
    printf '%s\n' "$out" | sed "s/^/$vm|/" >> "$raw"
  else
    echo "VM $vm 접속 실패" >> "$raw"
  fi
done

csv=""
if [ -n "$name" ]; then
  mkdir -p "$here/results/stage6"
  csv="$here/results/stage6/$name.sentinel.csv"
fi
PYTHONIOENCODING=utf-8 python "$here/sentinel_events.py" "$raw" "${since:-0}" "${until:-0}" "${inject:-0}" "$csv"
