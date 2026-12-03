#!/usr/bin/env bash
# 로컬 Compose 전용: 예매·선점을 비운다 (좌석·공연은 유지). 운영 VM에서는 쓰지 않는다.
set -euo pipefail
cd "$(dirname "$0")/../.."
c="docker compose -f compose.dev.yaml"
# 비밀번호 없이 컨테이너 안 로컬 소켓으로 접속 (값을 출력하지 않음)
$c exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "TRUNCATE bookings"'
$c exec -T redis redis-cli FLUSHDB >/dev/null
echo "reset: bookings 비움, Redis 키 비움"
