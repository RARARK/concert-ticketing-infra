#!/usr/bin/env bash
# S1 Redis 마스터 장애 실험 1회 (S1 지시서 5절 2단계 R1~R4). Windows Git Bash에서 실행한다.
#
# 사용: scenarios/S1-failure/run_redis_case.sh <stop|vmstop|sigstop|failover> <ID> [기준초=30] [장애초=60] [복구후초=90]
#   stop      현재 마스터에서 systemctl stop redis-server      → 장애초 뒤 systemctl start redis-server   (R1, 장애초 60)
#   vmstop    현재 마스터 VM 정지 (ct_vm_power stop --yes)      → 장애초 뒤 ct_vm_power start --yes        (R2, 장애초 120)
#   sigstop   systemctl kill -s STOP redis-server (응답 없음)  → 장애초 뒤 systemctl kill -s CONT        (R3, 장애초 30)
#   failover  web-1 Sentinel에 SENTINEL FAILOVER mymaster (계획된 전환, 옛 마스터가 살아 있음) → 복구 없음 (R4)
#
# 순서: 현재 마스터 확인(ct_redis_master) → backend-stats 시작 → Redis 장부 시작(LEDGER_WEB의 앱 컨테이너, 전체 시간 동안)
#       → 기준 구간 → 주입 → 장애 구간 → 복구 → 복구 후 구간 → 장부 끝 → 회수·check(지금 마스터) → 대조
#       → sentinel-events(--inject) → backend-stats 회수 → 끝 마스터 기록
# 배경 부하 L0(k6, 공연 1)는 사람이 따로 켠다 (3-3). 이 도구는 L0를 시작하지 않는다.
#
# 환경변수: LEDGER_WEB (기본 web-2: web-1은 Sentinel도 있어 W 실험과 섞지 않으려고), LEDGER_RATE (기본 50), LEDGER_CONC (기본 4)
#   HOLD_LEDGER (기본 1): 선점 장부(db_ledger.sh HOLD_ONLY=1, loadgen → LB → 앱 worker)도 함께 돌려 실제 앱 경로의 손실을 잰다
#     (앱 세션 결과 2-3: 쓰기 도구의 풀은 gunicorn worker 풀과 별개라 "같은 redis-py 동작" 근거일 뿐). 큰 시드 공연 52~101 필요
#   HOLD_RATE (기본 5건/초, worker 5)
# 결과: tools/results/stage6/<ID>.{case.txt,redisledger.csv,redisledger.log,redischeck.txt,report.txt,sentinel.csv,dbledger.csv,holds.txt}
#       tools/results/stats/<ID>.<vm>.csv
# 주입 시각: stop·sigstop은 마스터 VM 시계, vmstop은 loadgen 시계, failover는 web-1 시계 (모두 timesyncd, 3-1)
# 비밀번호는 VM 안 sentinel.conf·컨테이너 환경변수에서만 읽고 출력하지 않는다.
set -euo pipefail

mode="${1:-}"
id="${2:-}"
base_s="${3:-30}"
fault_s="${4:-60}"
after_s="${5:-90}"
case "$mode" in stop | vmstop | sigstop | failover) ;; *) echo "모드: stop|vmstop|sigstop|failover" >&2; exit 2 ;; esac
[[ "$id" =~ ^[A-Za-z0-9._-]{1,40}$ ]] || { echo "ID는 영문·숫자·._- 40자 이내" >&2; exit 2; }
for v in "$base_s" "$fault_s" "$after_s"; do [[ "$v" =~ ^[0-9]{1,4}$ ]] || { echo "초는 숫자" >&2; exit 2; }; done
lw="${LEDGER_WEB:-web-2}"
rate="${LEDGER_RATE:-50}"
hold_ledger="${HOLD_LEDGER:-1}"
hold_rate="${HOLD_RATE:-5}"
conc="${LEDGER_CONC:-4}"

here="$(cd "$(dirname "$0")" && pwd)"
tools="$here/../../tools"
. "$here/../../tools/ct-env.sh"
ct_load
res="$tools/results/stage6"
mkdir -p "$res"
[ -n "${CT_PORT[$lw]:-}" ] || { echo "LEDGER_WEB=$lw 이 output에 없다" >&2; exit 2; }
[ -e "$res/$id.case.txt" ] && { echo "이미 결과가 있다: $res/$id.case.txt" >&2; exit 3; }
case_txt="$res/$id.case.txt"
note() { echo "[$id] $*"; echo "$*" >> "$case_txt"; }

master=$(ct_redis_master) || { echo "현재 마스터를 알 수 없다 (ha-status.sh 확인)" >&2; exit 4; }
note "mode=$mode start_master=$master ledger_web=$lw rate=$rate conc=$conc base=$base_s fault=$fault_s after=$after_s"
total=$(( base_s + fault_s + after_s ))

# Sentinel 명령 (web-1). 비밀번호는 VM 안 sentinel.conf에서
read -r -d '' failover_script << 'R' || true
REDISCLI_AUTH=$(awk '$1 == "requirepass" { gsub(/"/, "", $2); print $2; exit }' /etc/redis/sentinel.conf)
export REDISCLI_AUTH
b=$(date +%s%3N); out=$(redis-cli --no-auth-warning -p 26379 sentinel failover mymaster); rc=$?; e=$(date +%s%3N)
echo "failover $b $e $rc $out"
R

# 주입·복구. 출력 형식은 fault.sh와 같다: <동작> <시작 ms> <완료 ms> <rc>
act() {
  local a="$1" b e rc=0
  case "$a" in
    stop | start) ct_ssh "$master" "b=\$(date +%s%3N); sudo systemctl $a redis-server; rc=\$?; e=\$(date +%s%3N); echo \"$a \$b \$e \$rc\"" | tr -d '\r' ;;
    STOP | CONT) ct_ssh "$master" "b=\$(date +%s%3N); sudo systemctl kill -s $a redis-server; rc=\$?; e=\$(date +%s%3N); echo \"sig$a \$b \$e \$rc\"" | tr -d '\r' ;;
    vmstop | vmstart)
      b=$(ct_ssh loadgen 'date +%s%3N' | tr -d '\r')
      ct_vm_power "${a#vm}" "$master" --yes >&2 || rc=$?
      e=$(ct_ssh loadgen 'date +%s%3N' | tr -d '\r')
      echo "$a $b $e $rc" ;;
    failover) ct_ssh web-1 'sudo bash -s' <<< "$failover_script" | tr -d '\r' ;;
  esac
}

if [ "$hold_ledger" = 1 ]; then
  seeds=$(echo "SELECT count(*) FROM concerts WHERE id BETWEEN 52 AND 101;" | ct_ssh db-1 "sudo -u postgres psql -X -d ticketing -At" | tr -d '\r')
  [ "$seeds" = 50 ] || { echo "[$id] 선점 장부에 큰 시드(공연 52~101)가 필요하다 (지금 $seeds개). tools/seed-large.sh apply 또는 HOLD_LEDGER=0" >&2; exit 4; }
fi
echo "[$id] backend-stats 시작"
"$tools/backend-stats.sh" start "$id" $(( total + 120 ))

echo "[$id] Redis 장부 시작 ($lw 앱 컨테이너, ${total}s, ${rate}/s)"
ct_ssh "$lw" "mkdir -p ~/s1 && test ! -e ~/s1/$id.redisledger.csv" || { echo "$lw에 이미 $id 장부가 있다" >&2; exit 3; }
ct_scp_to "$lw" "$tools/rpo-redis-ledger.py" s1/rpo-redis-ledger.py
ct_ssh "$lw" "cd ~/s1 && { setsid nohup sh -c 'sudo docker exec -i app python - write $id $total $rate $conc < rpo-redis-ledger.py > $id.redisledger.csv 2> $id.redisledger.log' < /dev/null > /dev/null 2>&1 & echo \$! > $id.redisledger.pid; }"
t_start=$(ct_now_ms)
if [ "$hold_ledger" = 1 ]; then
  echo "[$id] 선점 장부 시작 (loadgen → LB, ${hold_rate}/s, 공연 52~101)"
  HOLD_ONLY=1 CONCERTS=52-101 WORKERS=5 "$here/db_ledger.sh" start "$id" "$hold_rate" "$total"
fi
sleep 5
ok_lines=$(ct_ssh "$lw" "grep -c ',ok,' ~/s1/$id.redisledger.csv || true" | tr -d '\r')
[ "${ok_lines:-0}" -gt 0 ] || { echo "[$id] 중단: 장부에 ok가 없다 (장애 주입 안 함). $lw ~/s1/$id.redisledger.log 확인" >&2; exit 4; }
note "ledger_start_pc_ms=$t_start ok_after_5s=$ok_lines"

sleep $(( base_s > 5 ? base_s - 5 : 0 ))
case "$mode" in
  stop) inj=stop rec=start ;;
  sigstop) inj=STOP rec=CONT ;;
  vmstop) inj=vmstop rec=vmstart ;;
  failover) inj=failover rec="" ;;
esac
# 주입 뒤 도구가 중간에 끝나도(SSH 실패·Ctrl+C) 복구는 시도한다. 특히 sigstop을 남겨 두면 Redis가 멈춘 채로 남는다
pending_rec=""
on_exit() {
  if [ -n "$pending_rec" ]; then
    echo "[$id] 중간 종료: 복구($pending_rec)를 시도한다" >&2
    act "$pending_rec" >&2 || echo "[$id] 복구 실패: 사람이 직접 복구 ($pending_rec, $master)" >&2
  fi
}
trap on_exit EXIT
pending_rec="$rec"
inj_line=$(act "$inj") || inj_line="$inj 0 0 ssh-fail"
note "inject: $inj_line"
inj_ms=$(awk '{print $2}' <<< "$inj_line")
[[ "$inj_ms" =~ ^[0-9]{13}$ ]] || { echo "[$id] 주입 결과를 읽지 못했다: $inj_line" >&2; exit 5; }

sleep "$fault_s"
if [ -n "$rec" ]; then
  rec_line=$(act "$rec") || rec_line="$rec 0 0 ssh-fail"
  note "recover: $rec_line"
  [ "$(awk '{print $4}' <<< "$rec_line")" = 0 ] || { echo "[$id] 복구 실패: $rec_line" >&2; exit 5; }
  pending_rec=""
fi

echo "[$id] 복구 후 ${after_s}s 관찰, 장부 끝 대기"
sleep "$after_s"
# PID 파일로 기다린다 (pgrep -f는 이 명령을 실행하는 원격 셸 자신도 잡는다)
ct_ssh "$lw" "p=\$(cat ~/s1/$id.redisledger.pid); for i in \$(seq 1 60); do kill -0 \$p 2> /dev/null || break; sleep 1; done; tail -1 ~/s1/$id.redisledger.log" | tr -d '\r'

echo "[$id] 회수·check (지금 마스터)"
ct_scp_from "$lw" "s1/$id.redisledger.csv" "$res/$id.redisledger.csv"
ct_scp_from "$lw" "s1/$id.redisledger.log" "$res/$id.redisledger.log"
ct_ssh "$lw" "cd ~/s1 && sudo docker exec -i app python - check $id < rpo-redis-ledger.py" | tr -d '\r' > "$res/$id.redischeck.txt"
end_master=$(ct_redis_master || echo unknown)
note "end_master=$end_master"

PYTHONIOENCODING=utf-8 python "$here/redis_ledger_report.py" "$res/$id.redisledger.csv" "$res/$id.redischeck.txt" --inject "$inj_ms" \
  | tee "$res/$id.report.txt"

if [ "$hold_ledger" = 1 ]; then
  echo "[$id] 선점 장부 회수·대조 (지금 마스터)"
  "$here/db_ledger.sh" stop "$id"
  "$here/db_ledger.sh" fetch "$id" > /dev/null
  "$here/db_ledger.sh" verify-holds "$id" | tee "$res/$id.holds.txt"
fi
echo "[$id] Sentinel 이벤트"
"$tools/sentinel-events.sh" --since $(( t_start - 5000 )) --inject "$inj_ms" --name "$id" || echo "  (sentinel-events 실패: 나중에 다시 실행)"

echo "[$id] backend-stats 회수"
"$tools/backend-stats.sh" stop "$id" || true
"$tools/backend-stats.sh" fetch "$id" || true
echo "[$id] 끝. 결과: $res/$id.*"
