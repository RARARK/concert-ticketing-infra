#!/usr/bin/env bash
# S1 백업 복원 RTO용 큰 시드 (S1 지시서 7절, 결정 13-4). Windows Git Bash에서 실행한다.
#
# 사용: tools/seed-large.sh status            공연·좌석·예매 수 (공연 1과 그 밖)
#       tools/seed-large.sh apply [--yes]     공연 2~101 × 1,000석, 예매 70%를 db-1에 넣는다 (복제로 db-2에 감)
#       tools/seed-large.sh remove [--yes]    공연 2 이후의 예매·좌석·공연을 지운다 (공연 1은 그대로)
#   SQL만 보기: tools/seed-large.sh sql apply|remove   (로컬 시험용, VM에 접속하지 않음)
#
# 가정 ("운영 1년치"): 공연 100개 × 1,000석 = 좌석 10만, 예매 70% = 7만 건, 서로 다른 사용자 3.5만 명 (로컬 시험 실측)
#   - 좌석 id = (공연 - 1) × 1000 + 번호(1~1000). 공연 1의 좌석(1~1000)과 겹치지 않는다. 구역·열·번호는 앱 시드와 같은 배치
#   - 예매 여부 = (7 × 번호 + 공연) mod 10 < 7 → 공연마다 정확히 700석 (7과 10은 서로소). 빈 300석은 S1 DB 장부가 쓴다
#   - user_id = md5(사용자 번호)::uuid, 사용자 번호 = (공연 × 1000 + 번호) mod 50000. hold_id = gen_random_uuid()
#   - 다시 실행해도 같은 결과 (ON CONFLICT DO NOTHING). 한 트랜잭션
# 공연 1(시험용)은 건드리지 않는다. reset-test-data.sh는 시드가 있으면 공연 1 예매만 지운다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
results="$here/results"
log="$results/seed-large.log"

die() { echo "seed-large: $*" >&2; exit 2; }

sql_apply() {
  cat << 'SQL'
BEGIN;
INSERT INTO concerts (id, title, venue, starts_at, price)
SELECT c, 'S1 Seed Concert ' || c, 'Seed Hall',
       timestamptz '2027-01-01 19:00:00+09' + (c - 2) * interval '3 days', 99000
FROM generate_series(2, 101) AS c
ON CONFLICT (id) DO NOTHING;
INSERT INTO seats (id, concert_id, zone, row_no, seat_no)
SELECT (c - 1) * 1000 + s, c, (ARRAY['A', 'B', 'C', 'D'])[(s - 1) / 250 + 1], ((s - 1) % 250) / 25 + 1, (s - 1) % 25 + 1
FROM generate_series(2, 101) AS c, generate_series(1, 1000) AS s
ON CONFLICT DO NOTHING;
INSERT INTO bookings (concert_id, seat_id, user_id, hold_id, created_at)
SELECT c, (c - 1) * 1000 + s, md5(((c * 1000 + s) % 50000)::text)::uuid, gen_random_uuid(),
       timestamptz '2026-01-01 00:00:00+09' + ((c * 1000 + s) % 365) * interval '1 day'
FROM generate_series(2, 101) AS c, generate_series(1, 1000) AS s
WHERE (7 * s + c) % 10 < 7
ON CONFLICT DO NOTHING;
COMMIT;
ANALYZE concerts;
ANALYZE seats;
ANALYZE bookings;
SQL
}

sql_remove() {
  cat << 'SQL'
BEGIN;
DELETE FROM bookings WHERE concert_id <> 1;
DELETE FROM seats WHERE concert_id <> 1;
DELETE FROM concerts WHERE id <> 1;
COMMIT;
SQL
}

sql_status() {
  cat << 'SQL'
SELECT 'concerts', count(*) FILTER (WHERE id = 1), count(*) FILTER (WHERE id <> 1) FROM concerts
UNION ALL SELECT 'seats', count(*) FILTER (WHERE concert_id = 1), count(*) FILTER (WHERE concert_id <> 1) FROM seats
UNION ALL SELECT 'bookings', count(*) FILTER (WHERE concert_id = 1), count(*) FILTER (WHERE concert_id <> 1) FROM bookings
UNION ALL SELECT 'db_bytes', pg_database_size('ticketing'), 0;
SQL
}

psql_on() { ct_ssh "$1" "sudo -u postgres psql -X -d ticketing -At -F ' ' -v ON_ERROR_STOP=1"; }

show() {
  echo "         (공연 1) (그 밖)  — $1"
  sql_status | psql_on "$1" | tr -d '\r' | sed 's/^/  /'
}

confirm() {
  [ "$2" = yes ] && return 0
  [ -t 0 ] || die "확인 질문을 받을 터미널이 없다. 사람이 직접 실행하거나, 대화에서 승인한 경우 --yes"
  read -r -p "$1 계속하려면 seed 입력: " ans
  [ "$ans" = seed ] || die "취소"
}

case "${1:-}" in
  sql)
    case "${2:-}" in apply) sql_apply ;; remove) sql_remove ;; *) die "sql apply|remove" ;; esac
    exit 0 ;;
  status | apply | remove) ;;
  *) die "사용: status | apply [--yes] | remove [--yes] | sql apply|remove" ;;
esac
yes=no
case "${2:-}" in --yes) yes=yes ;; "") ;; *) die "알 수 없는 인자: $2" ;; esac

ct_load
mkdir -p "$results"
case "$1" in
  status)
    show db-1
    [ -n "${CT_PORT[db-2]:-}" ] && show db-2
    ;;
  apply | remove)
    show db-1
    confirm "db-1에 큰 시드를 ${1}한다 (공연 1은 그대로)." "$yes"
    t0=$(ct_now_ms)
    "sql_$1" | psql_on db-1 > /dev/null
    t1=$(ct_now_ms)
    echo "$1 완료: $(( t1 - t0 )) ms"
    show db-1
    if [ -n "${CT_PORT[db-2]:-}" ]; then
      sleep 3
      show db-2
    fi
    echo "$(date --iso-8601=seconds) $1 ms=$(( t1 - t0 ))" >> "$log"
    ;;
esac
