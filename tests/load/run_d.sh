#!/usr/bin/env bash
# D: 처리 성능 단계 부하 (k6 constant-arrival-rate, GET /seats). Windows Git Bash에서 실행한다.
#
# 사용: ./run_d.sh <이름> [단계 RPS 목록="25 50 100 200 300 400"] [단계초=60]
# 예:   ./run_d.sh d2-lb-1                          # 가상 라우터 LB 경유 (2단 구성 전체, web 전부)
#       D_MODE=direct TARGET_WEB=web-1 ./run_d.sh d2-web1-1   # web 1대 앱 직접 (노드당 처리량, S2 외삽 근거)
#
# 환경변수
#   D_MODE      lb(기본): loadgen → 공용 LB IP(Hairpin) → HAProxy → 앱
#               direct : loadgen → web 사설 IP:8000(앱 직접). 연결 행렬상 차단이므로 실행 동안만 대상 web의 ufw에
#                        "loadgen → 8000" 임시 허용을 넣고 끝나면(중단 포함) 지운다 (지시서 6절: 임시 허용하고 기록)
#   TARGET_WEB  direct·sar 대상 web (기본 web-1)
#   D_PATH      요청 경로 (기본 /seats. 3단계 앱이면 /api/concerts/1/seats 등)
#
# 단계마다: 대상 web·loadgen에서 sar(CPU, NIC) 시작 → loadgen에서 k6 → 결과 회수
# 단계 사이 10초 휴식. 실패율 20% 이상이거나 p95가 3초를 넘으면 다음 단계를 실행하지 않는다 (과부하 지속 방지).
# 결과: results/<이름>/<RPS>.k6.json, .web-sar.txt, .lg-sar.txt, 요약 results/<이름>/summary.txt
#
# 2단계 변경 (2026-12-04): 공용 IP·포트는 terraform output에서 받고(tools/ct-env.sh) 배포별 known_hosts 사용.
set -euo pipefail

name="${1:?결과 이름}"
steps="${2:-25 50 100 200 300 400}"
dur="${3:-60}"
mode="${D_MODE:-lb}"
target="${TARGET_WEB:-web-1}"
path="${D_PATH:-/seats}"
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "이름은 영문·숫자·._-만" >&2; exit 2; }
[[ "$path" =~ ^/[A-Za-z0-9/_.-]*$ ]] || { echo "D_PATH 형식 오류" >&2; exit 2; }

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../tools/ct-env.sh"
ct_load
[ -n "${CT_PORT[$target]:-}" ] || { echo "TARGET_WEB=$target 이 output에 없다" >&2; exit 2; }
out="$here/results/$name"
mkdir -p "$out"
web() { ct_ssh "$target" "$@"; }
lg() { ct_ssh loadgen "$@"; }

case "$mode" in
  lb) base="http://$CT_LB_IP" ;;
  direct) base="http://${CT_IP[$target]}:8000" ;;
  *) echo "D_MODE는 lb 또는 direct" >&2; exit 2 ;;
esac

if [ "$mode" = direct ]; then
  lg_ip="${CT_IP[loadgen]}"
  echo "[$name] 임시 허용: $target ufw ← $lg_ip tcp 8000 (끝나면 삭제)"
  web "sudo ufw insert 1 allow proto tcp from $lg_ip to any port 8000 comment d-temp > /dev/null && sudo ufw status | grep d-temp"
  cleanup() {
    echo "[$name] 임시 허용 삭제"
    web "sudo ufw delete allow proto tcp from $lg_ip to any port 8000 > /dev/null; sudo ufw status | grep -c d-temp || true"
  }
  trap cleanup EXIT
  echo "임시 허용 $target loadgen→8000 $(date --iso-8601=seconds)" >> "$out/notes.txt"
fi

ct_scp_to loadgen "$here/seats-step.js" seats-step.js
lg "mkdir -p ~/d/$name"
echo "[$name] 사전 확인 ($mode)"
lg "curl -s -m 3 -o /dev/null -w '$path %{http_code} %{size_download}B %{time_total}s\n' $base$path"

for r in $steps; do
  sar_n=$(( dur + 4 ))
  echo "[$name] ${r} RPS × ${dur}s"
  web "LC_ALL=C nohup sar -u -n DEV 1 $sar_n < /dev/null > /tmp/d-web-$r.txt 2>&1 &"
  lg  "LC_ALL=C nohup sar -u 1 $sar_n < /dev/null > /tmp/d-lg-$r.txt 2>&1 &"
  sleep 1
  lg "TARGET=$base REQ_PATH=$path RATE=$r DURATION=${dur}s OUT=\$HOME/d/$name/$r.k6.json k6 run --quiet --no-color ~/seats-step.js > ~/d/$name/$r.k6.log 2>&1" || true  # threshold 실패 시 exit 99
  sleep 4
  ct_scp_from loadgen "d/$name/$r.k6.json" "$out/$r.k6.json"
  ct_scp_from "$target" "/tmp/d-web-$r.txt" "$out/$r.web-sar.txt"
  ct_scp_from loadgen "/tmp/d-lg-$r.txt" "$out/$r.lg-sar.txt"
  line=$(PYTHONIOENCODING=utf-8 python "$here/summarize_d.py" "$out" "$r")
  echo "  $line"
  echo "$line" >> "$out/summary.txt"
  if echo "$line" | grep -q "STOP"; then echo "[$name] 중단 기준 도달: 다음 단계 생략"; break; fi
  sleep 10
done
echo "[$name] 끝. 요약: $out/summary.txt"
