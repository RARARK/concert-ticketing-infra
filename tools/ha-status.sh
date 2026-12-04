#!/usr/bin/env bash
# 5B 가용성 구성 상태 요약 (5B 지시서 8절 확인용). Windows Git Bash에서 실행한다. 바꾸는 것은 없다(읽기만).
#
# 사용: tools/ha-status.sh [redis|db|all]   (기본 all)
#   redis: 각 Redis의 INFO replication 요약, Sentinel 3곳(redis-1·redis-2·web-1)이 본 마스터·복제본 수·다른 Sentinel 수·
#          quorum·CKQUORUM, Sentinel 로그의 TILT 횟수(시계 튐으로 판정이 30초 멈춘 횟수)
#   db:    각 DB의 역할(pg_is_in_recovery), 프라이머리의 pg_stat_replication·복제 슬롯, 복제본의 수신 상태·재생 지연,
#          db-2 백업 로그 마지막 3줄·보관 파일 수
# 비밀번호는 VM 안 설정 파일에서 읽어 REDISCLI_AUTH(환경변수)로만 넘긴다. 출력에 비밀번호가 나오지 않는 항목만 고른다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
what="${1:-all}"
case "$what" in redis | db | all) ;; *) echo "사용: $0 [redis|db|all]" >&2; exit 2 ;; esac
ct_load

has_vm() { [ -n "${CT_PORT[$1]:-}" ]; }

redis_status() {
  local vm
  echo "== Redis 복제 (INFO replication)"
  for vm in redis-1 redis-2; do
    has_vm "$vm" || { echo "-- $vm: 없음"; continue; }
    echo "-- $vm"
    ct_ssh "$vm" 'sudo bash -s' << 'R' || echo "  (실패)"
REDISCLI_AUTH=$(awk '$1 == "requirepass" { gsub(/"/, "", $2); print $2; exit }' /etc/redis/concert.conf)
export REDISCLI_AUTH
redis-cli --no-auth-warning -h 127.0.0.1 info replication | tr -d '\r' \
  | grep -E '^(role|connected_slaves|slave[0-9]+|master_host|master_link_status|master_last_io_seconds_ago|master_repl_offset|slave_repl_offset)[:]' \
  | sed 's/^/  /'
echo "  clients $(redis-cli --no-auth-warning -h 127.0.0.1 info clients | tr -d '\r' | grep -E '^connected_clients:' | cut -d: -f2)"
R
  done
  echo "== Sentinel (redis-1·redis-2·web-1)"
  for vm in redis-1 redis-2 web-1; do
    has_vm "$vm" || { echo "-- $vm: 없음"; continue; }
    echo "-- $vm"
    ct_ssh "$vm" 'sudo bash -s' << 'R' || echo "  (실패)"
[ -f /etc/redis/sentinel.conf ] || { echo "  Sentinel 없음"; exit 0; }
# Sentinel이 설정을 다시 쓰면 값을 따옴표로 감싼다 (2026-12-05 VM 확인) → 따옴표 제거
REDISCLI_AUTH=$(awk '$1 == "requirepass" { gsub(/"/, "", $2); print $2; exit }' /etc/redis/sentinel.conf)
export REDISCLI_AUTH
echo "  service $(systemctl is-active redis-sentinel)"
redis-cli --no-auth-warning -p 26379 sentinel master mymaster | tr -d '\r' | paste - - \
  | grep -E '^(ip|port|flags|num-slaves|num-other-sentinels|quorum|down-after-milliseconds|failover-timeout)[[:space:]]' \
  | tr '\t' '=' | tr '\n' ' ' | sed 's/^/  /'
echo
echo "  ckquorum: $(redis-cli --no-auth-warning -p 26379 sentinel ckquorum mymaster | tr -d '\r')"
echo "  tilt 횟수: $(grep -c '+tilt' /var/log/redis/redis-sentinel.log 2> /dev/null || true), switch-master 횟수: $(grep -c '+switch-master' /var/log/redis/redis-sentinel.log 2> /dev/null || true)"
R
  done
}

db_status() {
  local vm
  echo "== PostgreSQL"
  for vm in db-1 db-2; do
    has_vm "$vm" || { echo "-- $vm: 없음"; continue; }
    echo "-- $vm"
    ct_ssh "$vm" 'sudo bash -s' << 'R' || echo "  (실패)"
q() { runuser -u postgres -- psql -X -At -F ' ' -c "$1" 2>&1 | sed 's/^/    /'; }
rec=$(runuser -u postgres -- psql -X -Atc 'SELECT pg_is_in_recovery()' 2>&1)
if [ "$rec" = f ]; then
  echo "  역할: 프라이머리"
  echo "  pg_stat_replication (client state sync replay_lag lsn_diff_bytes):"
  q "SELECT client_addr, state, sync_state, coalesce(replay_lag::text, '-'), pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) FROM pg_stat_replication"
  echo "  복제 슬롯 (name active wal_status safe_wal_size):"
  q "SELECT slot_name, active, wal_status, coalesce(safe_wal_size::text, '-') FROM pg_replication_slots"
elif [ "$rec" = t ]; then
  echo "  역할: 복제본 (recovery)"
  echo "  수신 (status sender slot):"
  q "SELECT status, sender_host, slot_name FROM pg_stat_wal_receiver"
  echo "  마지막 재생 트랜잭션 이후 (초, 쓰기가 없으면 커진다):"
  q "SELECT coalesce(round(extract(epoch FROM now() - pg_last_xact_replay_timestamp()))::text, '-')"
else
  echo "  상태 확인 실패: $rec"
fi
if [ -f /var/log/concert-backup/backup.log ]; then
  echo "  백업 로그 마지막 3줄:"
  tail -3 /var/log/concert-backup/backup.log | sed 's/^/    /'
  echo "  보관 파일 수: $(find /var/backups/concert -maxdepth 1 -name 'ticketing-*.dump' | wc -l)"
fi
R
  done
}

case "$what" in
  redis) redis_status ;;
  db) db_status ;;
  all) redis_status; db_status ;;
esac
