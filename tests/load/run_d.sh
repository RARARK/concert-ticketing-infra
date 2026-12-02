#!/usr/bin/env bash
# D: web 1대 처리 성능. loadgen → web 사설 IP 직접(LB 없음) /seats 단계 부하.
# Windows Git Bash에서 실행한다 (VM SSH는 Windows에서만 됨).
#
# 사용: ./run_d.sh <이름> <ssh_공용IP> <web_사설IP> [단계 RPS 목록="25 50 100 200 300 400"] [단계초=60]
# 예:   ./run_d.sh d-1 10.0.x.x 192.168.0.x
#
# 단계마다: web·loadgen에서 sar(CPU, NIC) 시작 → loadgen에서 k6 (constant-arrival-rate) → 결과 회수
# 단계 사이 10초 휴식. 실패율 20% 이상이거나 p95가 3초를 넘으면 다음 단계를 실행하지 않는다 (과부하 지속 방지).
# 결과: results/<이름>/<RPS>.k6.json, .web-sar.txt, .lg-sar.txt, 요약 results/<이름>/summary.txt
set -euo pipefail

name="${1:?결과 이름}"
ssh_ip="${2:?ssh 공용 IP}"
web_ip="${3:?web 사설 IP}"
steps="${4:-25 50 100 200 300 400}"
dur="${5:-60}"
web_port="${WEB_PORT:-2201}"
lg_port="${LOADGEN_PORT:-2210}"

here="$(cd "$(dirname "$0")" && pwd)"
out="$here/results/$name"
mkdir -p "$out"
ssh_opt=(-o BatchMode=yes -o ConnectTimeout=10)
web() { ssh "${ssh_opt[@]}" -p "$web_port" "ubuntu@$ssh_ip" "$@"; }
lg() { ssh "${ssh_opt[@]}" -p "$lg_port" "ubuntu@$ssh_ip" "$@"; }

scp -q "${ssh_opt[@]}" -P "$lg_port" "$here/seats-step.js" "ubuntu@$ssh_ip:seats-step.js"
lg "mkdir -p ~/d/$name"
echo "[$name] 사전 확인"
lg "curl -s -m 3 -o /dev/null -w '/seats %{http_code} %{size_download}B %{time_total}s\n' http://$web_ip/seats"

for r in $steps; do
  sar_n=$(( dur + 4 ))
  echo "[$name] ${r} RPS × ${dur}s"
  web "LC_ALL=C nohup sar -u -n DEV 1 $sar_n < /dev/null > /tmp/d-web-$r.txt 2>&1 &"
  lg  "LC_ALL=C nohup sar -u 1 $sar_n < /dev/null > /tmp/d-lg-$r.txt 2>&1 &"
  sleep 1
  lg "TARGET=http://$web_ip RATE=$r DURATION=${dur}s OUT=\$HOME/d/$name/$r.k6.json k6 run --quiet --no-color ~/seats-step.js > ~/d/$name/$r.k6.log 2>&1" || true  # threshold 실패 시 exit 99
  sleep 4
  scp -q "${ssh_opt[@]}" -P "$lg_port" "ubuntu@$ssh_ip:d/$name/$r.k6.json" "$out/$r.k6.json"
  scp -q "${ssh_opt[@]}" -P "$web_port" "ubuntu@$ssh_ip:/tmp/d-web-$r.txt" "$out/$r.web-sar.txt"
  scp -q "${ssh_opt[@]}" -P "$lg_port" "ubuntu@$ssh_ip:/tmp/d-lg-$r.txt" "$out/$r.lg-sar.txt"
  line=$(PYTHONIOENCODING=utf-8 python "$here/summarize_d.py" "$out" "$r")
  echo "  $line"
  echo "$line" >> "$out/summary.txt"
  if echo "$line" | grep -q "STOP"; then echo "[$name] 중단 기준 도달: 다음 단계 생략"; break; fi
  sleep 10
done
echo "[$name] 끝. 요약: $out/summary.txt"
