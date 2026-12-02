#!/usr/bin/env bash
# S1 장애 실험 1회 실행 (Windows Git Bash 등, VM에 SSH 가능한 PC에서 실행).
#
# 순서: loadgen에서 probe 시작 → 기준 구간 → web에서 장애 주입(fault.sh) → 관찰 → 복구 → 복구 후 관찰
#       → probe 종료 대기 → CSV·장애 기록 회수 → analyze.py 실행
#
# 사용: ./run_case.sh <stop|pause|netdrop|vmstop|none> <이름> <ssh_공용IP> <lb_공용IP> [기준초=30] [장애초=180] [복구후초=90]
# 예:   ./run_case.sh stop c-stop-1 10.0.x.x 10.0.y.y
#       ./run_case.sh none dry-1 10.0.x.x 10.0.y.y 5 10 5   # 장애 없이 진행 순서만 검증
#
# 전제: loadgen에 ~/probe.sh, 장애 대상 web에 ~/fault.sh가 있고, 이 PC에서 공개키로 SSH 접속된다.
# vmstop: web VM을 CloudStack API로 정지·시작한다 (WSL의 tools/cs_vm_power.py, --yes). 대상 VM 이름은 VM_NAME 환경변수.
#         주입·복구 시각은 probe와 같은 loadgen 시계로 API 호출 직전·직후를 기록한다 (형식: vmstop <직전ms> <완료ms> <rc>).
#         복구 줄의 두 번째 값은 start 요청 시각, 세 번째 값은 start 작업 완료(VM Running) 시각이다.
# 포트: web-1 2201, loadgen 2210 (terraform/spike 기본값). 다르면 WEB_PORT, LOADGEN_PORT 환경변수로 바꾼다.
#
# 2026-12-01 수정: (1) probe를 띄우는 ssh에 stdin을 넘기지 않아 ssh가 probe 종료까지 돌아오지 않던 문제
#                  (주입이 probe 종료 뒤에 일어남) → < /dev/null, PID 파일 사용
#                  (2) pgrep -f가 대기 루프 자신을 찾아 끝나지 않던 문제 → PID로 대기
#                  (3) 주입 직전에 probe 동작(PID 생존, CSV 증가)을 확인하고 아니면 중단
set -euo pipefail

mode="${1:?stop|pause|netdrop|vmstop|none}"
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
  netdrop) inject=netdrop; recover=netrestore ;;
  vmstop) inject=vmstop; recover=vmstart; : "${VM_NAME:?vmstop은 VM_NAME 필요}" ;;
  none) inject=none; recover=none ;;
  *) echo "mode는 stop, pause, netdrop, vmstop, none 중 하나" >&2; exit 2 ;;
esac

here="$(cd "$(dirname "$0")" && pwd)"
wsl_repo="/mnt/c/Users/ksi06/projects/concert-ticketing-infra"
outdir="$here/results"
mkdir -p "$outdir"
ssh_opt=(-o BatchMode=yes -o ConnectTimeout=10)
web() { ssh "${ssh_opt[@]}" -p "$web_port" "ubuntu@$ssh_ip" "$@"; }
lg() { ssh "${ssh_opt[@]}" -p "$lg_port" "ubuntu@$ssh_ip" "$@"; }

# 장애 주입·복구. none 모드는 web 시계로 시각만 기록한다 (형식은 fault.sh와 같음)
act() {
  if [ "$1" = none ]; then
    web 't=$(date +%s%3N); echo "none $t $t 0"'
  elif [ "$1" = vmstop ] || [ "$1" = vmstart ]; then
    local a=${1#vm} b e rc=0
    b=$(lg 'date +%s%3N')
    MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-24.04 -- python3 "$wsl_repo/tools/cs_vm_power.py" "$wsl_repo/terraform/spike/terraform.tfvars" \
      "$a" --name "$VM_NAME" --yes >&2 || rc=$?
    e=$(lg 'date +%s%3N')
    echo "$1 $b $e $rc"
  else
    web "sudo ~/fault.sh $1"
  fi
}

total_s=$(( base_s + fault_s + after_s ))
csv="results/$name.csv"
pidf="results/$name.pid"

echo "[$name] 사전 확인: 대상 컨테이너 상태, netdrop 규칙 잔존 여부"
web 'hostname; sudo docker ps -a --filter name=spike-web --format "{{.Names}} {{.Status}}"; sudo iptables -t raw -S PREROUTING | grep -c spike-netdrop || true'
if lg "test -e ~/$csv"; then
  echo "[$name] 이미 결과가 있다: loadgen ~/$csv (이름을 바꾸거나 지운 뒤 다시 실행)" >&2
  exit 3
fi

echo "[$name] probe 시작 (${total_s}s)"
# stdin·stdout·stderr를 모두 떼어야 ssh가 바로 돌아온다.
# 'mkdir && nohup ... &'로 쓰면 목록 전체가 서브셸로 백그라운드에 들어가 ssh 채널을 붙잡으므로 ';'로 나눈다.
lg "mkdir -p ~/results; nohup ~/probe.sh http://$lb_ip/ ~/$csv $total_s 500 2 < /dev/null > ~/results/$name.probe.log 2>&1 & echo \$! > ~/$pidf"
start_epoch=$(date +%s)

sleep "$base_s"
# 주입 직전 점검: probe가 살아 있고 CSV에 기준 구간 요청이 쌓였는지
lines=$(lg "kill -0 \$(cat ~/$pidf) && wc -l < ~/$csv" || echo 0)
min_lines=$base_s   # 0.5초 간격이면 기준 구간에 약 2*base_s줄. 절반 이상이면 동작 중으로 본다
if [ "${lines:-0}" -lt "$min_lines" ]; then
  echo "[$name] 중단: probe가 동작하지 않는다 (CSV ${lines:-0}줄, 기대 ${min_lines}줄 이상). 장애를 주입하지 않음" >&2
  exit 4
fi
echo "[$name] probe 동작 확인: CSV ${lines}줄 (시작 후 $(( $(date +%s) - start_epoch ))s)"

echo "[$name] 장애 주입: $inject"
inj_line=$(act "$inject")
echo "  $inj_line"

sleep "$fault_s"
echo "[$name] 복구: $recover"
rec_line=$(act "$recover")
echo "  $rec_line"

echo "[$name] probe 종료 대기"
lg "while kill -0 \$(cat ~/$pidf) 2>/dev/null; do sleep 1; done; tail -1 ~/results/$name.probe.log"

echo "[$name] 결과 회수"
scp -q "${ssh_opt[@]}" -P "$lg_port" "ubuntu@$ssh_ip:$csv" "$outdir/$name.csv"
printf '%s\n%s\n' "$inj_line" "$rec_line" > "$outdir/$name.fault.txt"

inj_ms=$(echo "$inj_line" | awk '{print $2}')
rec_ms=$(echo "$rec_line" | awk '{print $2}')
echo "[$name] 분석"
PYTHONIOENCODING=utf-8 python "$here/analyze.py" "$outdir/$name.csv" --inject "$inj_ms" --recover "$rec_ms" \
  | tee "$outdir/$name.analysis.txt"

echo "[$name] 사후 확인: 대상 컨테이너 상태, netdrop 규칙 잔존 여부"
web 'hostname; sudo docker ps -a --filter name=spike-web --format "{{.Names}} {{.Status}}"; sudo iptables -t raw -S PREROUTING | grep -c spike-netdrop || true' || echo "  (web 접속 실패: VM 부팅 중일 수 있음)"
