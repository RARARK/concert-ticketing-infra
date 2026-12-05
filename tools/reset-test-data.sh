#!/usr/bin/env bash
# 시험 데이터 정리 (4단계 지시서 3-3, 2단계 결과 9-7 절차). Windows Git Bash에서 실행한다.
#
# 사용: tools/reset-test-data.sh status        예매 수·남은 선점 키·좌석 상태만 본다 (바꾸지 않음)
#       tools/reset-test-data.sh reset [--yes] 선점 키가 모두 만료되길 기다린 뒤 예매를 모두 지운다
#
# reset 순서
#   1. 현재 상태 출력 (예매 수, Redis hold:*·holdinfo:*·queue:* 키 수, LB 좌석 상태 A/H/S 개수)
#   2. 선점 키가 남아 있으면 0이 될 때까지 기다린다 (TTL 만료. 최대 HOLD_WAIT_MAX초, 기본 330).
#      키를 직접 지우지 않는다: 진행 중인 시험이 있으면 그 결과를 망가뜨리므로 기다리는 쪽이 안전하다
#   3. 확인 질문 ("reset" 입력. --yes면 생략: 사람이 대화에서 승인했을 때만 쓴다)
#   4. db-1: 공연 1의 예매만 지운다. 큰 시드(S1, 공연 2 이후, tools/seed-large.sh)가 없으면 예전처럼
#      TRUNCATE bookings RESTART IDENTITY, 있으면 DELETE FROM bookings WHERE concert_id = 1 (시드 예매는 남김, S1 지시서 3-3)
#      + 시드 공연의 장부용 빈 좌석((7s + 공연) mod 10 ≥ 7) 예매도 지운다 (S1 db_ledger가 남긴 것. 남기면 다음 장부가
#      앞 좌석에서 409만 받아 장애 구간 기록이 비게 된다, 2026-12-05). 한 트랜잭션, 지운 뒤 시드 수가 같은지 확인
#      DB는 db-1 고정이다. S1 DB 승격(4단계) 뒤에는 reset을 쓰지 않는다 (5단계 재구축으로 복구)
#   4-1. 현재 Redis 마스터: queue:* 키 삭제 (5단계 대기열: 순번·대기 줄·입장자·속도 버킷·줄 선 시각·매진 표시).
#        선점 키가 0이 된 뒤(시험이 끝난 뒤)라 지운다. 특히 매진 표시가 남으면 다음 시험이 바로 매진으로 시작한다
#   5. 확인: 예매 0, 좌석 1,000석 모두 A (좌석 스냅샷 TTL 1초라 최대 10초 재시도)
#   기록: tools/results/reset.log (시각, 지우기 전 예매 수, 결과)
#
# 앱 지표 카운터는 그대로다 (측정은 구간 increase()로 본다. 초기화가 필요하면 deploy-web.sh flags로 앱 재생성).
# Redis는 현재 마스터 VM에 붙는다 (ct_redis_master: Sentinel에 묻는다. 5B 검토 반영, 2026-12-05. 페일오버 뒤 redis-1이
# 복제본이면 키 수를 복제본에서 세거나 DEL이 READONLY로 실패했다). 실행 시작 때 한 번 정한다.
# Redis 비밀번호는 그 VM 안에서 root만 읽는 /etc/redis/concert.conf에서 읽어 REDISCLI_AUTH로 넘긴다
# (concert.conf는 Redis가 다시 쓰지 않는 include 파일이라 따옴표가 붙지 않는다)
# (명령줄·출력에 나오지 않음). KEYS는 막혀 있어 SCAN을 쓴다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
results="$here/results"
mkdir -p "$results"
log="$results/reset.log"
concert=1
seat_total=1000
wait_max="${HOLD_WAIT_MAX:-330}"
[[ "$wait_max" =~ ^[0-9]{1,4}$ ]] || { echo "HOLD_WAIT_MAX는 초(숫자)" >&2; exit 2; }

die() { echo "reset-test-data: $*" >&2; exit 2; }

psql_db() { ct_ssh db-1 "sudo -u postgres psql -d ticketing -At -v ON_ERROR_STOP=1"; }
# 공연 1(시험용) 예매 수. 시드 공연(2 이후) 예매는 따로 센다
bookings_count() { echo "SELECT count(*) FROM bookings WHERE concert_id = $concert;" | psql_db | tr -d '\r'; }
# 시드 공연의 좌석 번호 s = seat_id - (공연 - 1) × 1000. 시드 예매는 (7s + 공연) mod 10 < 7 좌석에만 있고,
# 나머지(≥ 7) 빈 좌석은 S1 장부(scenarios/S1-failure/db_ledger.py)가 쓴다 → 그 좌석의 예매 = 장부가 남긴 것
ledger_cond="concert_id <> $concert AND (7 * (seat_id - (concert_id - 1) * 1000) + concert_id) % 10 >= 7"
seed_bookings_count() { echo "SELECT count(*) FROM bookings WHERE concert_id <> $concert AND NOT ($ledger_cond);" | psql_db | tr -d '\r'; }
ledger_bookings_count() { echo "SELECT count(*) FROM bookings WHERE $ledger_cond;" | psql_db | tr -d '\r'; }

# hold:*, holdinfo:*, queue:* 키 수 ("<hold> <holdinfo> <queue>")
# shellcheck disable=SC2016  # Redis VM에서 확장
hold_keys() {
  ct_ssh "$redis_vm" 'sudo bash -c '\''
export REDISCLI_AUTH=$(awk "/^requirepass /{print \$2}" /etc/redis/concert.conf)
[ "$(redis-cli --no-auth-warning ping)" = PONG ] || { echo "FAIL redis 인증"; exit 1; }
a=$(redis-cli --no-auth-warning --scan --pattern "hold:*" | wc -l)
b=$(redis-cli --no-auth-warning --scan --pattern "holdinfo:*" | wc -l)
q=$(redis-cli --no-auth-warning --scan --pattern "queue:*" | wc -l)
echo "$a $b $q"
'\''' | tr -d '\r'
}

# queue:* 키 삭제 → 남은 수 0 확인 (SCAN + DEL 100개씩. FLUSHALL·KEYS는 막혀 있음)
# shellcheck disable=SC2016  # Redis VM에서 확장
queue_reset() {
  local left
  left=$(ct_ssh "$redis_vm" 'sudo bash -c '\''
export REDISCLI_AUTH=$(awk "/^requirepass /{print \$2}" /etc/redis/concert.conf)
[ "$(redis-cli --no-auth-warning ping)" = PONG ] || { echo "FAIL redis 인증"; exit 1; }
redis-cli --no-auth-warning --scan --pattern "queue:*" | xargs -r -n 100 redis-cli --no-auth-warning DEL > /dev/null
redis-cli --no-auth-warning --scan --pattern "queue:*" | wc -l
'\''' | tr -d '\r') || die "$redis_vm 대기열 키 삭제 실패: $left"
  [ "$left" = 0 ] || die "대기열 키가 남아 있다: $left"
  echo "대기열 키 queue:* 삭제, 남은 키 0"
}

# LB 좌석 상태 개수 ("A=… H=… S=…")
# QUEUE_ENABLED=true면 입장하지 않은 요청은 좌석 조회가 403(not_admitted)이다 (2026-12-04 B2에서 reset이 여기서 멈춤).
# 그때는 같은 형식으로 DB·Redis에서 센다: S = 그 공연 예매 수, H = hold:* 키 수, A = 나머지.
# (앱의 좌석 상태도 예매(S)와 Redis 선점(H)으로 만든다. 좌석 캐시 TTL은 1초라 LB 확인을 건너뛰어도 늦게 보이는 시간은 1초 이하)
seat_states() {
  local body code
  body=$(curl -sS -m 5 -w '\n%{http_code}' "http://$CT_LB_IP/api/concerts/$concert/seats") || return 1
  code=${body##*$'\n'}; body=${body%$'\n'*}
  if [ "$code" = 403 ] && [[ "$body" == *not_admitted* ]]; then
    local total s hk h
    total=$(echo "SELECT count(*) FROM seats WHERE concert_id=$concert;" | psql_db | tr -d '\r')
    s=$(echo "SELECT count(*) FROM bookings b JOIN seats s ON s.id=b.seat_id WHERE s.concert_id=$concert;" | psql_db | tr -d '\r')
    hk=$(hold_keys_checked); h=${hk%% *}
    echo "total=$total A=$((total - s - h)) H=$h S=$s"
    echo "  (대기열 켜짐: LB 좌석 조회 403 → DB·Redis로 셈)" >&2
    return 0
  fi
  [ "$code" = 200 ] || { echo "좌석 조회 HTTP $code" >&2; return 1; }
  printf '%s' "$body" | python -c "
import json, sys
from collections import Counter
s = json.load(sys.stdin)['seats']
c = Counter(s)
print(f'total={len(s)} A={c.get(\"A\", 0)} H={c.get(\"H\", 0)} S={c.get(\"S\", 0)}')
"
}

# hold_keys 결과가 "<숫자> <숫자> <숫자>"인지 (인증 실패·접속 실패를 0개로 오해하지 않게)
hold_keys_checked() {
  local hk
  hk=$(hold_keys) || die "$redis_vm 선점 키 조회 실패: $hk"
  [[ "$hk" =~ ^[0-9]+\ [0-9]+\ [0-9]+$ ]] || die "$redis_vm 선점 키 조회 결과 형식 오류: $hk"
  echo "$hk"
}

show() {
  local hk h hi q
  hk=$(hold_keys_checked)
  echo "예매(bookings): 공연 $concert $(bookings_count)건, 큰 시드 $(seed_bookings_count)건, 장부가 남긴 것 $(ledger_bookings_count)건"
  read -r h hi q <<< "$hk"
  echo "Redis($redis_vm) 선점 키: hold:* ${h}개, holdinfo:* ${hi}개 / 대기열 키: queue:* ${q}개"
  echo "좌석(LB): $(seat_states)"
}

cmd_reset() {
  local yes="$1" hk n before t0 st h hi q seed led
  show
  t0=$SECONDS
  while :; do
    hk=$(hold_keys_checked)
    read -r h hi q <<< "$hk"
    n=$(( h + hi ))
    [ "$n" -eq 0 ] && break
    [ $((SECONDS - t0)) -ge "$wait_max" ] && die "선점 키가 ${wait_max}초 동안 남아 있다 (시험이 아직 돌고 있는지 확인)"
    echo "  선점 키 $n개 남음 → 만료 대기 ($((SECONDS - t0))초 경과)"
    sleep 10
  done
  echo "선점 키 0개"
  before=$(bookings_count)
  if [ "$yes" != yes ]; then
    [ -t 0 ] || die "확인 질문을 받을 터미널이 없다. 사람이 직접 실행하거나, 대화에서 승인한 경우 --yes"
    read -r -p "예매 ${before}건을 모두 지운다 (공연·좌석은 유지). 계속하려면 reset 입력: " ans
    [ "$ans" = reset ] || die "취소"
  fi
  seed=$(seed_bookings_count)
  led=$(ledger_bookings_count)
  if [ "$seed" = 0 ] && [ "$led" = 0 ]; then
    echo "TRUNCATE bookings RESTART IDENTITY;" | psql_db > /dev/null
  else
    printf '%s\n' "BEGIN;" "DELETE FROM bookings WHERE concert_id = $concert;" \
      "DELETE FROM bookings WHERE $ledger_cond;" "COMMIT;" | psql_db > /dev/null
    [ "$(seed_bookings_count)" = "$seed" ] || die "시드 예매 수가 바뀌었다 ($seed → $(seed_bookings_count))"
    [ "$(ledger_bookings_count)" = 0 ] || die "지운 뒤에도 장부 예매가 남아 있다"
    echo "큰 시드 예매 ${seed}건은 그대로 둠 (공연 $concert 예매와 장부가 남긴 예매 ${led}건을 지움)"
  fi
  [ "$(bookings_count)" = 0 ] || die "지운 뒤에도 공연 $concert 예매가 남아 있다"
  queue_reset
  for _ in $(seq 1 10); do
    st=$(seat_states)
    [ "$st" = "total=$seat_total A=$seat_total H=0 S=0" ] && break
    sleep 1
  done
  echo "좌석(LB): $st"
  if [ "$st" = "total=$seat_total A=$seat_total H=0 S=0" ]; then
    echo "$(date --iso-8601=seconds) reset OK bookings_before=$before seats=$st" >> "$log"
    echo "정리 완료 (기록: $log)"
  else
    echo "$(date --iso-8601=seconds) reset WARN bookings_before=$before seats=$st" >> "$log"
    die "예매는 지웠지만 좌석이 모두 A가 아니다: $st"
  fi
}

ct_load
redis_vm=$(ct_redis_master) || die "현재 Redis 마스터를 알 수 없다"
case "${1:-}" in
  status) show ;;
  reset)
    case "${2:-}" in "") cmd_reset no ;; --yes) cmd_reset yes ;; *) die "reset [--yes]" ;; esac ;;
  *) die "사용: status | reset [--yes]" ;;
esac
