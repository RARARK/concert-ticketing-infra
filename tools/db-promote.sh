#!/usr/bin/env bash
# PostgreSQL 복제본 수동 승격 (5B 지시서 5-2, 골격). Windows Git Bash에서 실행한다. 시간 측정·절차 문서는 6~7단계(S1).
#
# 사용: tools/db-promote.sh <승격할 VM: db-2|db-1> [--fence|--no-fence]
#   1. 확인: 대상이 복제본(pg_is_in_recovery = t)인지, 수신 상태·마지막 재생 시각 기록
#   2. 옛 프라이머리 막기(fence, 기본): SSH가 되면 옛 프라이머리의 PostgreSQL을 멈추고 mask한다 → 두 곳이 동시에 쓰기를
#      받는 갈라짐(split brain)을 막는다 (5B 지시서 5-3 주의 ②). SSH가 안 되면(장애 시험) 그대로 진행하고 기록만 남긴다
#   3. 승격: SELECT pg_promote(true, 60) → pg_is_in_recovery = f 확인
#   4. 다음 단계 안내: 앱 전환은 tools/deploy-web.sh db-host <대상> (결정 5). 자동으로 하지 않는다
# 실행 전 사람 확인(대상 이름 입력)을 받는다. 결과: tools/results/db-promote.log (단계별 시각 ms)
# 되돌리기(옛 프라이머리를 복제본으로)는 pg_rewind 또는 다시 만들기 → 6~7단계 절차 문서에서 정한다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
results="$here/results"
mkdir -p "$results"
log="$results/db-promote.log"

target="${1:-}"
fence=yes
case "${2:-}" in --no-fence) fence=no ;; --fence | '') ;; *) echo "알 수 없는 옵션: $2" >&2; exit 2 ;; esac
case "$target" in
  db-2) old=db-1 ;;
  db-1) old=db-2 ;;
  *) echo "사용: $0 <db-2|db-1> [--fence|--no-fence]" >&2; exit 2 ;;
esac
ct_load
[ -n "${CT_PORT[$target]:-}" ] || { echo "$target 가 output에 없다 (db_replica_enabled?)" >&2; exit 2; }

mark() { echo "$(date --iso-8601=seconds) $(ct_now_ms) $target $*" | tee -a "$log"; }
psql_on() { ct_ssh "$1" "sudo -u postgres psql -X -At -c \"$2\""; }

# 1. 확인
rec=$(psql_on "$target" 'SELECT pg_is_in_recovery()' | tr -d '\r') || { echo "$target 접속 실패" >&2; exit 1; }
[ "$rec" = t ] || { echo "$target 는 복제본이 아니다 (pg_is_in_recovery=$rec). 이미 승격됐는지 확인" >&2; exit 1; }
echo "$target 수신 상태: $(psql_on "$target" 'SELECT status, sender_host FROM pg_stat_wal_receiver' | tr -d '\r' | tr '\n' ' ')"
echo "$target 마지막 재생 시각: $(psql_on "$target" 'SELECT pg_last_xact_replay_timestamp()' | tr -d '\r')"
echo
echo "$target 를 프라이머리로 승격한다. 옛 프라이머리 $old 막기: $fence"
printf '계속하려면 대상 이름(%s)을 입력: ' "$target"
read -r answer < /dev/tty
[ "$answer" = "$target" ] || { echo "취소"; exit 1; }
mark "start fence=$fence"

# 2. 옛 프라이머리 막기
if [ "$fence" = yes ]; then
  if ct_ssh "$old" 'sudo systemctl stop postgresql@16-main && sudo systemctl mask postgresql@16-main' 2> /dev/null; then
    mark "fenced $old (stop+mask)"
  else
    mark "fence_unreachable $old (SSH 실패, 그대로 진행)"
  fi
fi

# 3. 승격
out=$(psql_on "$target" 'SELECT pg_promote(true, 60)' | tr -d '\r') || out=error
mark "pg_promote=$out"
rec=$(psql_on "$target" 'SELECT pg_is_in_recovery()' | tr -d '\r') || rec=error
[ "$rec" = f ] || { mark "FAIL still_recovery=$rec"; exit 1; }
mark "promoted"

# 4. 다음 단계
echo
echo "승격 완료. 다음: 앱 전환  tools/deploy-web.sh db-host $target [--probe <이름>]"
echo "백업 cron은 호스트 두 개 + target_session_attrs=read-write라 다음 회차부터 새 프라이머리를 덤프한다 (backup.log의 server=)"
[ "$fence" = yes ] && echo "옛 프라이머리 $old 는 mask 상태다. 복제본으로 되돌리는 절차는 6~7단계 문서 (unmask는 그때)"
