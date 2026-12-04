#!/usr/bin/env bash
# S2 측정 1회 실행 (4·5단계 지시서: L0 워밍업 + L3 스파이크, 회차 사이 정리). Windows Git Bash에서 실행한다.
#
# 사용: tools/run-s2-measure.sh <ID> <EXPECT_LOCK_MODE> <EXPECT_CACHE_ENABLED> <QUEUE 0|1> [SPIKE_VUS(기본 1000)]
#   예: tools/run-s2-measure.sh B1 redis true 0
#       tools/run-s2-measure.sh B2 redis true 1
#
# 순서: reset → L0(20 VU 1분) → reset → backend-stats 시작 → L3(0 → N VU 10초, 3분 유지, 원시 CSV)
#       → slim → (QUEUE=1이면 s2_queue.py) → stats fetch → slim·요약 JSON을 PC로 → 단계별 표 → DB 중복 예매 확인
# 전제: 플래그는 deploy-web.sh flags로 미리 바꾸고 check로 확인. loadgen ~/load의 k6 파일이 저장소 tests/load와 같아야 한다
#       (k6 setup이 EXPECT_*·QUEUE와 서버 /api/version이 다르면 멈춘다).
# reset은 --yes로 실행한다: 이 스크립트를 실행하는 것 자체가 측정 승인이다.
# 출력의 IP·VM 이름 접두사는 가린다. 결과: tools/results/stage5/<ID>.{slim.csv.gz,json,stages.md,stages.json} (gitignore,
# JSON에는 LB 주소가 들어 있다). loadgen 쪽 원본·로그: ~/load/results/<ID>*
set -u

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
ct_load > /dev/null 2>&1 || { echo "ct_load 실패 (terraform output)" >&2; exit 2; }
cd "$CT_REPO" || exit 2

[ "$#" -ge 4 ] || { sed -n '3,6p' "$0"; exit 2; }
id=$1 lock=$2 cache=$3 q=$4 vus=${5:-1000}
[[ "$id" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "ID는 영문·숫자·._-" >&2; exit 2; }
[[ "$lock" =~ ^(none|redis)$ && "$cache" =~ ^(true|false)$ && "$q" =~ ^[01]$ && "$vus" =~ ^[1-9][0-9]{0,3}$ ]] \
  || { echo "인자 형식: <ID> none|redis true|false 0|1 [VU]" >&2; exit 2; }

mask() { sed -E 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/<IP>/g; s/ct-[0-9]+-/ct-<prefix>-/g'; }
out=tools/results/stage5
mkdir -p "$out"
common="-e BASE_URL=http://$CT_LB_IP -e EXPECT_LOCK_MODE=$lock -e EXPECT_CACHE_ENABLED=$cache -e QUEUE=$q"

echo "##### $id L0"
tools/reset-test-data.sh reset --yes 2>&1 | tail -1 | mask
ct_ssh loadgen "cd ~/load && k6 run -q --no-color $common -e TEST_ID=$id-L0 -e STEPS=20 -e STEP_HOLD=1m s2-baseline.js > results/$id-L0.log 2>&1; echo rc=\$?; grep -E '요청 |결과별' results/$id-L0.log" 2>&1 | mask

echo "##### $id L3-$vus"
tools/reset-test-data.sh reset --yes 2>&1 | tail -1 | mask
tools/backend-stats.sh start "s5-$id-1" 400 2>&1 | tail -1
ct_ssh loadgen "cd ~/load && K6_CSV_TIME_FORMAT=unix_milli k6 run -q --no-color --out csv=results/$id.raw.csv.gz $common -e TEST_ID=$id -e SPIKE_VUS=$vus -e SUMMARY_OUT=results/$id.json s2-spike.js > results/$id.log 2>&1; echo rc=\$?; grep STAGE results/$id.log | sed 's/.*msg=\"//; s/\" source.*//'; sed -n '/=== $id/,\$p' results/$id.log; python3 s2_stages.py slim results/$id.raw.csv.gz results/$id.slim.csv.gz; if [ $q = 1 ]; then python3 s2_queue.py results/$id.log; fi" 2>&1 | mask
tools/backend-stats.sh stop "s5-$id-1" > /dev/null
tools/backend-stats.sh fetch "s5-$id-1" 2>&1 | grep -E "^(db|redis)-[0-9]+:"
for f in "$id.slim.csv.gz" "$id.json"; do ct_scp_from loadgen "load/results/$f" "$out/$f"; done
PYTHONIOENCODING=utf-8 python tests/load/s2_stages.py report "$out/$id.json" "$out/$id.slim.csv.gz" --json "$out/$id.stages.json" > "$out/$id.stages.md"
echo "SELECT count(*), count(DISTINCT seat_id) FROM bookings;" | ct_ssh db-1 "sudo -u postgres psql -d ticketing -At" | sed 's/^/bookings,distinct=/'
echo "##### done"
