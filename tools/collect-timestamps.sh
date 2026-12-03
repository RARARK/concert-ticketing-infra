#!/usr/bin/env bash
# 모든 VM의 프로비저닝 시각 기록(/var/lib/provision-timestamps)을 모아 구간표를 만든다 (지시서 3절 구간).
# Windows Git Bash에서 실행. 접속 정보는 terraform output (tools/ct-env.sh).
#
# 사용: tools/collect-timestamps.sh <이름> [기준 epoch ms]
#   기준을 주면(예: measure_rebuild.sh의 t0) 각 단계를 그 기준부터의 초로도 보여 준다.
# 결과: tools/results/<이름>.timestamps.txt (원본) , <이름>.timestamps.table.txt (구간표)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
name="${1:?결과 이름}"
t0="${2:-}"
out="$here/results"
mkdir -p "$out"
ct_load

raw="$out/$name.timestamps.txt"
: > "$raw"
for vm in "${!CT_PORT[@]}"; do
  if lines=$(ct_ssh "$vm" 'cloud-init status 2>/dev/null | sed "s/^/#status /"; cat /var/lib/provision-timestamps' 2>/dev/null); then
    printf '%s\n' "$lines" | sed "s/^/$vm /" >> "$raw"
  else
    echo "$vm #status unreachable" >> "$raw"
  fi
done
PYTHONIOENCODING=utf-8 python "$here/timestamps_table.py" "$raw" ${t0:+--t0 "$t0"} | tee "$out/$name.timestamps.table.txt"
