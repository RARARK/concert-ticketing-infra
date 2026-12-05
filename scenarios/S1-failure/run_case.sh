#!/usr/bin/env bash
# S1 장애 실험 1회 실행 (Windows Git Bash에서 실행. VM SSH는 Windows에서만 됨).
#
# 순서: loadgen에서 probe 시작 → 기준 구간 → 대상 web에서 장애 주입(fault.sh) → 관찰 → 복구 → 복구 후 관찰
#       → probe 종료 대기 → CSV·장애 기록 회수 → analyze.py 실행
#
# 사용: ./run_case.sh <stop|pause|netdrop|vmstop|none> <이름> [기준초=30] [장애초=180] [복구후초=90]
# 예:   ./run_case.sh pause s2-pause-1                    # web-1의 앱 컨테이너 pause (2단 구성: HAProxy가 backup으로 넘겨야 함)
#       FAULT_CONTAINER=haproxy ./run_case.sh pause s2-hapause-1   # HAProxy 자체 pause (지시서 7단계 "남은 한계")
#       ./run_case.sh none dry-1 5 10 5                    # 장애 없이 진행 순서만 검증
#
# 환경변수
#   TARGET_WEB       장애 대상 web (기본 web-1, output ssh_ports의 키)
#   FAULT_CONTAINER  stop·pause 대상 컨테이너 (기본 app. haproxy도 가능)
#   FAULT_PORT       netdrop 포트 (기본 8080 = 가상 라우터 LB → HAProxy)
#   PROBE_PATH       probe 경로 (기본 /. 응답 JSON의 node로 응답한 web을 구분. 프론트를 켠 구성에서는 /api/version)
#
# 2단계 변경 (2026-12-03)
#   - 공용 IP·포트를 인자로 받지 않고 terraform output에서 받는다 (tools/ct-env.sh). 배포별 known_hosts + accept-new
#   - fault.sh·probe.sh를 매번 대상 VM에 복사한다 (재구축한 VM에는 없음)
#   - vmstop: VM 이름 대신 network_id + 사설 IP로 대상을 찾는다 (tools/cs_vm_power.py --network-id --ip)
# 이전 수정 (2026-12-01): probe ssh에 stdin을 넘기지 않음(< /dev/null, PID 파일), PID로 대기, 주입 직전 probe 동작 확인
set -euo pipefail

mode="${1:?stop|pause|netdrop|vmstop|none}"
name="${2:?결과 이름 (예: s2-pause-1)}"
base_s="${3:-30}"
fault_s="${4:-180}"
after_s="${5:-90}"
target="${TARGET_WEB:-web-1}"
container="${FAULT_CONTAINER:-app}"
fault_port="${FAULT_PORT:-8080}"
probe_path="${PROBE_PATH:-/}"

case "$mode" in
  stop) inject=stop; recover=start ;;
  pause) inject=pause; recover=unpause ;;
  netdrop) inject=netdrop; recover=netrestore ;;
  vmstop) inject=vmstop; recover=vmstart ;;
  none) inject=none; recover=none ;;
  *) echo "mode는 stop, pause, netdrop, vmstop, none 중 하나" >&2; exit 2 ;;
esac
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "이름은 영문·숫자·._-만" >&2; exit 2; }
[[ "$container" =~ ^(app|haproxy|frontend)$ ]] || { echo "FAULT_CONTAINER는 app·haproxy·frontend 중 하나" >&2; exit 2; }
[[ "$probe_path" =~ ^/[A-Za-z0-9/_.-]*$ ]] || { echo "PROBE_PATH 형식 오류" >&2; exit 2; }

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../tools/ct-env.sh"
ct_load
[ -n "${CT_PORT[$target]:-}" ] || { echo "TARGET_WEB=$target 이 output에 없다 (가능: $CT_WEBS)" >&2; exit 2; }
outdir="$here/results"
mkdir -p "$outdir"
web() { ct_ssh "$target" "$@"; }
lg() { ct_ssh loadgen "$@"; }

# 장애 주입·복구. none 모드는 web 시계로 시각만 기록한다 (형식은 fault.sh와 같음)
act() {
  if [ "$1" = none ]; then
    # shellcheck disable=SC2016  # 원격(web) 셸에서 펼친다
    web 't=$(date +%s%3N); echo "none $t $t 0"'
  elif [ "$1" = vmstop ] || [ "$1" = vmstart ]; then
    local a=${1#vm} b e rc=0
    b=$(lg 'date +%s%3N')
    MSYS_NO_PATHCONV=1 wsl.exe -d "$CT_WSL_DISTRO" -- python3 "$CT_WSL_REPO/tools/cs_vm_power.py" \
      "$CT_WSL_REPO/$CT_TF_DIR/terraform.tfvars" "$a" --network-id "$CT_NET_ID" --ip "${CT_IP[$target]}" --yes >&2 || rc=$?
    e=$(lg 'date +%s%3N')
    echo "$1 $b $e $rc"
  else
    web "sudo ~/fault.sh $1 $container $fault_port"
  fi
}

check_web() {
  web "hostname; sudo docker ps -a --format '{{.Names}} {{.Status}} {{.Image}}'; echo \"netdrop 규칙: \$(sudo iptables -t raw -S PREROUTING | grep -c ct-netdrop || true)\""
}

total_s=$(( base_s + fault_s + after_s ))
csv="results/$name.csv"
pidf="results/$name.pid"

echo "[$name] 대상 $target (${CT_IP[$target]}), 모드 $mode, 컨테이너 $container, probe http://<lb>$probe_path"
echo "[$name] 도구 복사: fault.sh → $target, probe.sh → loadgen"
ct_scp_to "$target" "$here/fault.sh" fault.sh
ct_scp_to loadgen "$here/probe.sh" probe.sh
web 'chmod +x ~/fault.sh'; lg 'chmod +x ~/probe.sh'

echo "[$name] 사전 확인: 컨테이너 상태, netdrop 규칙 잔존 여부"
check_web
if lg "test -e ~/$csv"; then
  echo "[$name] 이미 결과가 있다: loadgen ~/$csv (이름을 바꾸거나 지운 뒤 다시 실행)" >&2
  exit 3
fi

echo "[$name] probe 시작 (${total_s}s)"
# stdin·stdout·stderr를 모두 떼어야 ssh가 바로 돌아온다.
lg "mkdir -p ~/results; nohup ~/probe.sh http://$CT_LB_IP$probe_path ~/$csv $total_s 500 2 < /dev/null > ~/results/$name.probe.log 2>&1 & echo \$! > ~/$pidf"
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
# 기준 구간에 대상 web의 응답이 있어야 한다 (2026-12-05 s6-W1p-1: web -replace 뒤 몇 분 동안 가상 라우터 LB가
# web-2로만 보내 기준부터 web-1 응답 0 → 장애 주입이 서비스에 닿지 않아 무효). none 모드는 검사하지 않는다
if [ "$mode" != none ]; then
  # 같은 날 s6-W1p-2: 반대로 기준 구간 전부 web-1 → 장애 구간 실패가 부풀려짐. 대상 비율 20~80%만 진행 (2대 기준)
  # grep -c는 0건이면 종료 코드 1 → 원격에서 || true (여기서 || echo 0을 쓰면 "0" 두 줄이 되어 비교가 깨진다)
  hits=$(lg "grep -c -- '-$target,' ~/$csv || true" | tr -d '\r')
  okn=$(lg "awk -F, 'NR > 1 && \$4 == 200' ~/$csv | wc -l" | tr -d '\r')
  if ! [[ "$hits" =~ ^[0-9]+$ && "$okn" =~ ^[0-9]+$ ]] || [ "$okn" -lt 1 ] ||
    [ $((hits * 100 / okn)) -lt "${MIN_SHARE:-20}" ] || [ $((hits * 100 / okn)) -gt "${MAX_SHARE:-80}" ]; then
    echo "[$name] 중단: 기준 구간 $target 응답 ${hits}/${okn}회 (비율 ${MIN_SHARE:-20}~${MAX_SHARE:-80}% 밖, LB 분산이 치우침). 장애를 주입하지 않음" >&2
    exit 4
  fi
  echo "[$name] 기준 구간 $target 응답 ${hits}/${okn}회"
fi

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
ct_scp_from loadgen "$csv" "$outdir/$name.csv"
printf '%s\n%s\n' "$inj_line" "$rec_line" > "$outdir/$name.fault.txt"

inj_ms=$(echo "$inj_line" | awk '{print $2}')
rec_ms=$(echo "$rec_line" | awk '{print $2}')
echo "[$name] 분석"
PYTHONIOENCODING=utf-8 python "$here/analyze.py" "$outdir/$name.csv" --inject "$inj_ms" --recover "$rec_ms" \
  | tee "$outdir/$name.analysis.txt"

echo "[$name] 사후 확인: 컨테이너 상태, netdrop 규칙 잔존 여부"
check_web || echo "  (web 접속 실패: VM 부팅 중일 수 있음)"
