#!/usr/bin/env bash
# PostgreSQL 복제본 수동 승격 (5B 지시서 5-2). Windows Git Bash에서 실행한다. 시간 측정·절차 문서는 6~7단계(S1).
#
# 사용: tools/db-promote.sh <승격할 VM: db-2|db-1> [--fence|--no-fence]
#       tools/db-promote.sh check-backup <새 프라이머리 VM>   승격 뒤 백업이 새 프라이머리를 덤프하는지 (backup.log server=)
#
#   1. 확인: 대상이 복제본(pg_is_in_recovery = t)인지, 수신 상태·마지막 재생 시각 기록
#   2. 옛 프라이머리 막기(fence, 기본). 두 곳이 동시에 쓰기를 받는 갈라짐(split brain)을 막는다 (지시서 5-3 주의 ②)
#      2-1. SSH가 되면 PostgreSQL을 stop + mask (VM이 다시 켜져도 PostgreSQL이 뜨지 않게)
#      2-2. CloudStack API로 옛 프라이머리 VM을 정지(stopVirtualMachine)하고 상태가 Stopped인지 확인한다
#           (5B 검토 반영, 2026-12-05: SSH가 안 되는 장애에서 "기록만 남기고 진행"하면, 그 VM이 나중에 살아날 때
#           프라이머리로 뜬다 → 멈춘 것을 API로 확인하기 전에는 승격하지 않는다)
#      2-3. Stopped를 확인하지 못하면 승격하지 않고 멈춘다 (사람이 원인을 본 뒤 다시 실행)
#   3. 승격: SELECT pg_promote(true, 60) → pg_is_in_recovery = f 확인
#   4. 다음 단계 안내: 앱 전환은 tools/deploy-web.sh db-host <대상> (결정 5). 자동으로 하지 않는다.
#      백업 확인은 다음 cron 회차(10분 간격) 뒤 check-backup
# 옛 프라이머리 VM은 시작하지 않는다 (콘솔·API·terraform apply 모두). 2-1이 안 된 채(SSH 실패) 시작하면 PostgreSQL이
# 프라이머리로 뜬다. 되살리기(복제본으로 다시 붙이기: pg_rewind 또는 다시 만들기)는 6~7단계 절차 문서에서 정한다.
# --no-fence는 옛 프라이머리가 이미 없을 때(삭제·재구축)만 쓴다.
# 실행 전 사람 확인(대상 이름 입력)을 받는다. 결과: tools/results/db-promote.log (단계별 시각 ms)
# CloudStack API는 WSL의 cs_vm_power.py로 부른다 (ct_vm_power, 키는 WSL 쪽 tfvars, 출력 가림).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
results="$here/results"
mkdir -p "$results"
log="$results/db-promote.log"

die() { echo "db-promote: $*" >&2; exit 1; }
psql_on() { ct_ssh "$1" "sudo -u postgres psql -X -At -c \"$2\""; }

# 승격 뒤 백업 확인: db-2의 backup.log 마지막 status=ok 줄의 server=가 새 프라이머리 사설 IP인지
check_backup() {
  local new="$1" line srv
  [ -n "${CT_IP[$new]:-}" ] || die "$new 가 output에 없다"
  [ -n "${CT_PORT[db-2]:-}" ] || die "db-2(백업 VM)가 output에 없다"
  echo "백업 로그 마지막 3줄 (db-2):"
  ct_ssh db-2 'sudo tail -3 /var/log/concert-backup/backup.log' | tr -d '\r' | sed 's/^/  /'
  line=$(ct_ssh db-2 'sudo grep status=ok /var/log/concert-backup/backup.log | tail -1' | tr -d '\r') || die "db-2 접속 실패"
  srv=$(sed -n 's/.* server=\([^ ]*\).*/\1/p' <<< "$line")
  if [ "$srv" = "${CT_IP[$new]}" ]; then
    echo "OK: 마지막 성공 백업이 $new($srv)를 덤프했다"
  else
    echo "아직 아님: 마지막 성공 백업 server=$srv (기대 ${CT_IP[$new]}). 다음 회차(매 10분) 뒤 다시 확인" >&2
    return 1
  fi
}

if [ "${1:-}" = check-backup ]; then
  case "${2:-}" in db-1 | db-2) ;; *) echo "사용: $0 check-backup <db-1|db-2>" >&2; exit 2 ;; esac
  ct_load
  check_backup "$2"
  exit $?
fi

target="${1:-}"
fence=yes
case "${2:-}" in --no-fence) fence=no ;; --fence | '') ;; *) echo "알 수 없는 옵션: $2" >&2; exit 2 ;; esac
case "$target" in
  db-2) old=db-1 ;;
  db-1) old=db-2 ;;
  *) echo "사용: $0 <db-2|db-1> [--fence|--no-fence] | check-backup <db-1|db-2>" >&2; exit 2 ;;
esac
ct_load
[ -n "${CT_PORT[$target]:-}" ] || { echo "$target 가 output에 없다 (db_replica_enabled?)" >&2; exit 2; }

mark() { echo "$(date --iso-8601=seconds) $(ct_now_ms) $target $*" | tee -a "$log"; }

# 1. 확인
rec=$(psql_on "$target" 'SELECT pg_is_in_recovery()' | tr -d '\r') || { echo "$target 접속 실패" >&2; exit 1; }
[ "$rec" = t ] || { echo "$target 는 복제본이 아니다 (pg_is_in_recovery=$rec). 이미 승격됐는지 확인" >&2; exit 1; }
echo "$target 수신 상태: $(psql_on "$target" 'SELECT status, sender_host FROM pg_stat_wal_receiver' | tr -d '\r' | tr '\n' ' ')"
echo "$target 마지막 재생 시각: $(psql_on "$target" 'SELECT pg_last_xact_replay_timestamp()' | tr -d '\r')"
echo
echo "$target 를 프라이머리로 승격한다. 옛 프라이머리 $old 막기: $fence (yes면 $old VM을 CloudStack API로 정지한다)"
printf '계속하려면 대상 이름(%s)을 입력: ' "$target"
read -r answer < /dev/tty
[ "$answer" = "$target" ] || { echo "취소"; exit 1; }
mark "start fence=$fence"

# 2. 옛 프라이머리 막기
if [ "$fence" = yes ]; then
  # 2-1. PostgreSQL stop + mask (SSH가 될 때만)
  if ct_ssh "$old" 'sudo systemctl stop postgresql@16-main && sudo systemctl mask postgresql@16-main' 2> /dev/null; then
    mark "fence_pg $old stop+mask"
  else
    mark "fence_pg_unreachable $old (SSH 실패 → mask 못 함. VM을 다시 켜면 프라이머리로 뜬다)"
  fi
  # 2-2. VM 정지 → Stopped 확인. 이미 Stopped면 정지 요청은 건너뛴다
  st=$(ct_vm_power status "$old" 2> /dev/null | tail -1 | tr -d '\r') || st=error
  mark "fence_vm_state_before $old $st"
  if [ "$st" != Stopped ]; then
    r=$(ct_vm_power stop "$old" --yes 2> /dev/null | tail -1 | tr -d '\r') || true
    mark "fence_vm_stop $old ${r:-error}"
    st=$(ct_vm_power status "$old" 2> /dev/null | tail -1 | tr -d '\r') || st=error
  fi
  mark "fence_vm_state_after $old $st"
  # 2-3. Stopped가 아니면 승격하지 않는다
  if [ "$st" != Stopped ]; then
    mark "ABORT $old not_stopped ($st)"
    die "$old 가 Stopped로 확인되지 않아 승격하지 않았다. 'ct_vm_power status $old'(오류는 stderr)로 원인을 본 뒤 다시 실행"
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
echo "백업: 다음 cron 회차(10분 간격) 뒤  tools/db-promote.sh check-backup $target  (backup.log server=가 ${CT_IP[$target]}인지)"
if [ "$fence" = yes ]; then
  echo "주의: 옛 프라이머리 $old VM을 시작하지 않는다 (콘솔·API·apply 모두). 복제본으로 되돌리는 절차는 6~7단계 문서"
fi
