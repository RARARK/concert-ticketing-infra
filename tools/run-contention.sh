#!/usr/bin/env bash
# 같은 좌석 동시 선점 경합 시험 N회 (4단계 C1·C2, 5단계 C2′). Windows Git Bash에서 실행한다.
#
# 사용: tools/run-contention.sh <ID> [회수(기본 5)] [동시 인원(기본 200)]
#   예: tools/run-contention.sh C2p 5 200
#
# loadgen ~/apptest의 contention.py·apiclient.py(저장소 tests/app와 같아야 함)로 공용 LB에 실행한다.
# 매 회 빈 좌석 하나를 무작위로 고르고 선점 성공자 전원이 동시에 결제한다. 시작 전 reset 1회, 끝에 DB 중복 예매 확인.
# 결과: tools/results/stage5/<ID>.jsonl (IP·VM 이름 접두사 가림). 플래그는 deploy-web.sh flags로 미리 바꾼다.
set -u

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
ct_load > /dev/null 2>&1 || { echo "ct_load 실패 (terraform output)" >&2; exit 2; }
cd "$CT_REPO"

id=${1:?ID}; runs=${2:-5}; n=${3:-200}
[[ "$id" =~ ^[A-Za-z0-9._-]+$ && "$runs" =~ ^[1-9][0-9]?$ && "$n" =~ ^[1-9][0-9]{0,3}$ ]] \
  || { echo "인자 형식: <ID> [회수 1~99] [인원 1~9999]" >&2; exit 2; }
mask() { sed -E 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/<IP>/g; s/ct-[0-9]+-/ct-<prefix>-/g'; }
mkdir -p tools/results/stage5
out=tools/results/stage5/$id.jsonl
: > "$out"

tools/reset-test-data.sh reset --yes 2>&1 | tail -1 | mask
for _ in $(seq 1 "$runs"); do
  ct_ssh loadgen "cd ~/apptest && python3 contention.py --base-url http://$CT_LB_IP --n $n; echo rc=\$?" 2>&1 | mask | tee -a "$out"
done
echo "SELECT count(*), count(DISTINCT seat_id) FROM bookings;" | ct_ssh db-1 "sudo -u postgres psql -d ticketing -At" | sed 's/^/bookings,distinct=/'
