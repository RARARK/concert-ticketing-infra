#!/usr/bin/env bash
# S1 장애 실험 1회 실행 (Windows Git Bash 등, VM에 SSH 가능한 PC에서 실행).
#
# 순서: loadgen에서 probe 시작 → 기준 구간 → web에서 장애 주입(fault.sh) → 관찰 → 복구 → 복구 후 관찰
#       → probe 종료 대기 → CSV·장애 기록 회수 → analyze.py 실행
#
# 사용: ./run_case.sh <stop|pause> <이름> <ssh_공용IP> <lb_공용IP> [기준초=30] [장애초=180] [복구후초=90]
# 예:   ./run_case.sh stop c-stop-1 10.0.x.x 10.0.y.y
#
# 전제: loadgen에 ~/probe.sh, 장애 대상 web에 ~/fault.sh가 있고, 이 PC에서 공개키로 SSH 접속된다.
# 포트: web-1 2201, loadgen 2210 (terraform/spike 기본값). 다르면 WEB_PORT, LOADGEN_PORT 환경변수로 바꾼다.
set -euo pipefail

mode="${1:?stop|pause}"
name="${2:?결과 이름 (예: c-stop-1)}"
ssh_ip="${3:?ssh 공용 IP}"
lb_ip="${4:?lb 공용 IP}"
base_s="${5:-30}"
fault_s="${6:-180}"
after_s="${7:-90}"
web_port="${WEB_PORT:-2201}"
lg_port="${LOADGEN_PORT:-2210}"

case "$mode" in
  stop) inject=stop; recover=start ;;
  pause) inject=pause; recover=unpause ;;
  *) echo "mode는 stop 또는 pause" >&2; exit 2 ;;
esac

here="$(cd "$(dirname "$0")" && pwd)"
outdir="$here/results"
mkdir -p "$outdir"
ssh_opt=(-o BatchMode=yes -o ConnectTimeout=10)
web() { ssh "${ssh_opt[@]}" -p "$web_port" "ubuntu@$ssh_ip" "$@"; }
lg() { ssh "${ssh_opt[@]}" -p "$lg_port" "ubuntu@$ssh_ip" "$@"; }

total_s=$(( base_s + fault_s + after_s ))
echo "[$name] 사전 확인: 대상 컨테이너 상태"
web 'sudo docker ps -a --filter name=spike-web --format "{{.Names}} {{.Status}}"'

echo "[$name] probe 시작 (${total_s}s)"
lg "mkdir -p ~/results && nohup ~/probe.sh http://$lb_ip/ ~/results/$name.csv $total_s 500 2 > ~/results/$name.probe.log 2>&1 &"

sleep "$base_s"
echo "[$name] 장애 주입: docker $inject"
inj_line=$(web "sudo ~/fault.sh $inject")
echo "  $inj_line"

sleep "$fault_s"
echo "[$name] 복구: docker $recover"
rec_line=$(web "sudo ~/fault.sh $recover")
echo "  $rec_line"

echo "[$name] probe 종료 대기 (${after_s}s + 여유)"
sleep $(( after_s + 5 ))
lg "while pgrep -f 'probe.sh http://$lb_ip/ .*/$name.csv' > /dev/null; do sleep 1; done; tail -1 ~/results/$name.probe.log"

echo "[$name] 결과 회수"
scp -q "${ssh_opt[@]}" -P "$lg_port" "ubuntu@$ssh_ip:results/$name.csv" "$outdir/$name.csv"
printf '%s\n%s\n' "$inj_line" "$rec_line" > "$outdir/$name.fault.txt"

inj_ms=$(echo "$inj_line" | awk '{print $2}')
rec_ms=$(echo "$rec_line" | awk '{print $2}')
echo "[$name] 분석"
PYTHONIOENCODING=utf-8 python "$here/analyze.py" "$outdir/$name.csv" --inject "$inj_ms" --recover "$rec_ms" \
  | tee "$outdir/$name.analysis.txt"

echo "[$name] 사후 확인: 대상 컨테이너 상태"
web 'sudo docker ps -a --filter name=spike-web --format "{{.Names}} {{.Status}}"'
