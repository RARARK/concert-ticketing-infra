#!/usr/bin/env bash
# 로컬 Compose 전용: 결제 실패(402)·선점 만료·409 화면을 브라우저에서 직접 확인할 때 쓰는 도우미.
# Git Bash에서 실행. 운영 VM에서는 쓰지 않는다.
#   fail      앱을 PAYMENT_FAIL_RATE=1, HOLD_TTL_SECONDS=20으로 다시 띄움 (402, 만료 확인)
#   short     앱을 PAYMENT_FAIL_RATE=0, HOLD_TTL_SECONDS=20으로 다시 띄움 (409 seat_taken 확인)
#   drop      Redis의 선점 키를 모두 지움 → 결제하면 409 "선점 시간이 지났거나 취소됨"
#   steal Z R N   다른 사용자가 Z구역 R열 N번을 먼저 확정한 것처럼 DB에 넣음 → 내가 결제하면 409 seat_taken
#   restore   앱을 기본값(실패 0, TTL 300)으로 다시 띄움
set -euo pipefail
cd "$(dirname "$0")/../.."
c="docker compose -f compose.dev.yaml"

case "${1:-}" in
  fail)    PAYMENT_FAIL_RATE=1 HOLD_TTL_SECONDS=20 $c up -d app ;;
  short)   PAYMENT_FAIL_RATE=0 HOLD_TTL_SECONDS=20 $c up -d app ;;
  restore) $c up -d app ;;
  drop)
    keys=$($c exec -T redis redis-cli --scan --pattern 'hold*')
    [ -n "$keys" ] && echo "$keys" | $c exec -T redis sh -c 'xargs -r redis-cli DEL' >/dev/null
    $c exec -T redis sh -c 'redis-cli --scan --pattern "seats:*" | xargs -r redis-cli DEL' >/dev/null
    echo "선점 키 삭제" ;;
  steal)
    zone="${2:?구역(A~D)}"; row="${3:?열}"; no="${4:?번호}"
    [[ "$zone" =~ ^[A-D]$ && "$row" =~ ^[0-9]+$ && "$no" =~ ^[0-9]+$ ]] || { echo "형식: steal A 1 5"; exit 1; }
    $c exec -T postgres sh -c "psql -q -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -c \"INSERT INTO bookings (concert_id, seat_id, user_id, hold_id) SELECT 1, id, gen_random_uuid(), gen_random_uuid() FROM seats WHERE concert_id = 1 AND zone = '$zone' AND row_no = $row AND seat_no = $no\""
    echo "$zone구역 ${row}열 ${no}번을 다른 사용자 예매로 넣음" ;;
  *) sed -n '2,10p' "$0"; exit 1 ;;
esac
sleep 5
[ "${1}" = fail ] || [ "${1}" = short ] || [ "${1}" = restore ] && curl -s http://127.0.0.1:8000/api/version && echo || true
