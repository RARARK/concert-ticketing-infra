#!/usr/bin/env bash
# S1 DB 장부 실행·회수·대조 (S1 지시서 3-2·4단계). Windows Git Bash에서 실행한다.
#
# 사용: scenarios/S1-failure/db_ledger.sh start <ID> [건/초=1] [초=600]   loadgen에서 db_ledger.py를 백그라운드로
#       scenarios/S1-failure/db_ledger.sh stop <ID>                       끝내기 (SIGTERM, 요약은 로그에)
#       scenarios/S1-failure/db_ledger.sh fetch <ID>                      CSV·로그 → tools/results/stage6/
#       scenarios/S1-failure/db_ledger.sh verify <ID> <db-1|db-2>         장부의 booking_id가 그 DB에 모두 있는지
#       scenarios/S1-failure/db_ledger.sh verify-holds <ID>               (선점 장부) 장부의 hold_id가 지금 Redis 마스터에 있는지
#   start 환경변수: HOLD_ONLY=1 (결제 없이 선점만, 앱 세션 결과 2-3), CONCERTS (기본 2-101. 선점 장부는 52-101 권장), WORKERS (기본 2)
#   verify-holds: hold:{공연}:{좌석} == hold_id 가 아니면 손실. 선점 뒤 HOLD_TTL(기본 300)-10초가 지난 것은 스스로 풀렸을 수 있어 뺀다
#
# verify: 확정 응답(201/200 + booking_id)을 받은 id 중 DB에 없는 것 = DB RPO 손실. 없는 id는 장부 시각과 함께 출력한다.
# 승격 뒤에는 새 프라이머리(db-2)를 대상으로 한다. 시드 공연(2 이후)만 쓰므로 공연 1의 L0와 섞이지 않는다.
# 장부 파일에는 사용자 ID·응답 본문이 없다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../tools/ct-env.sh"
res="$here/../../tools/results/stage6"

die() { echo "db_ledger: $*" >&2; exit 2; }
sub="${1:-}"
id="${2:-}"
[[ "$id" =~ ^[A-Za-z0-9._-]+$ ]] || die "사용: start|stop|fetch|verify|verify-holds <ID> …  (ID는 영문·숫자·._-)"
ct_load

case "$sub" in
  start)
    rate="${3:-1}" dur="${4:-600}"
    [[ "$rate" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "건/초는 숫자"
    [[ "$dur" =~ ^[0-9]{1,5}$ ]] || die "초는 숫자"
    ct_ssh loadgen "mkdir -p ~/s1 && test ! -e ~/s1/$id.dbledger.csv" || die "loadgen에 이미 $id 장부가 있다"
    ct_scp_to loadgen "$here/db_ledger.py" s1/db_ledger.py
    # { … & echo \$!; }: cd까지 함께 백그라운드로 묶이면 \$!가 python이 아닌 서브셸이 된다
    concerts="${CONCERTS:-2-101}" extra=""
    [[ "$concerts" =~ ^[0-9]{1,3}-[0-9]{1,3}$ ]] || die "CONCERTS는 a-b"
    [ "${HOLD_ONLY:-0}" = 1 ] && extra="--hold-only"
    workers="${WORKERS:-2}"
    [[ "$workers" =~ ^[0-9]{1,2}$ ]] || die "WORKERS는 숫자"
    ct_ssh loadgen "cd ~/s1 && { setsid nohup python3 db_ledger.py --base http://$CT_LB_IP --out $id.dbledger.csv --rate $rate --duration $dur --concerts $concerts --workers $workers $extra > $id.dbledger.log 2>&1 < /dev/null & echo \$! > $id.dbledger.pid; }"
    sleep 3
    ct_ssh loadgen "head -1 ~/s1/$id.dbledger.log; wc -l < ~/s1/$id.dbledger.csv" | tr -d '\r'
    ;;
  stop)
    # PID 파일로 끝낸다 (pkill -f는 이 명령을 실행하는 원격 셸 자신도 잡는다). 요약이 로그에 쓰일 때까지 기다린다
    ct_ssh loadgen "p=\$(cat ~/s1/$id.dbledger.pid) && kill -TERM \$p 2> /dev/null && { for i in \$(seq 1 30); do kill -0 \$p 2> /dev/null || break; sleep 1; done; echo stopped; } || echo 'not running'"
    ;;
  fetch)
    mkdir -p "$res"
    ct_scp_from loadgen "s1/$id.dbledger.csv" "$res/$id.dbledger.csv"
    ct_scp_from loadgen "s1/$id.dbledger.log" "$res/$id.dbledger.log"
    echo "$res/$id.dbledger.csv"
    tail -n +2 "$res/$id.dbledger.log"
    ;;
  verify)
    db="${3:-}"
    case "$db" in db-1 | db-2) ;; *) die "verify <ID> <db-1|db-2>" ;; esac
    f="$res/$id.dbledger.csv"
    [ -f "$f" ] || die "$f 없음 (먼저 fetch)"
    # booking_id 열(7번째)만, 숫자만
    ids=$(awk -F, 'NR > 1 && $3 == "pay" && $7 ~ /^[0-9]+$/ { print $7 }' "$f" | sort -un | paste -sd, -)
    [ -n "$ids" ] || die "장부에 확정 건이 없다"
    n=$(tr ',' '\n' <<< "$ids" | wc -l)
    missing=$(echo "SELECT x FROM unnest('{$ids}'::bigint[]) AS x WHERE NOT EXISTS (SELECT 1 FROM bookings b WHERE b.id = x) ORDER BY x;" \
      | ct_ssh "$db" "sudo -u postgres psql -X -d ticketing -At -v ON_ERROR_STOP=1" | tr -d '\r')
    m=$(grep -c . <<< "$missing" || true)
    echo "장부 확정 ${n}건 중 $db에 없는 것: ${m}건"
    if [ "$m" -gt 0 ]; then
      echo "없는 booking_id (장부 시각 ms, 공연, 좌석):"
      while read -r b; do
        awk -F, -v b="$b" '$3 == "pay" && $7 == b { print "  " b " " $1 " " $5 " " $6 }' "$f"
      done <<< "$missing"
    fi
    ;;
  verify-holds)
    f="$res/$id.dbledger.csv"
    [ -f "$f" ] || die "$f 없음 (먼저 fetch)"
    ttl="${HOLD_TTL:-300}"
    [[ "$ttl" =~ ^[0-9]+$ ]] || die "HOLD_TTL은 초"
    rows=$(awk -F, 'NR > 1 && $3 == "hold" && $9 ~ /^[0-9a-f-]{36}$/ { print $1, $5, $6, $9 }' "$f")
    [ -n "$rows" ] || die "장부에 선점 성공이 없다"
    master=$(ct_redis_master) || die "현재 Redis 마스터를 알 수 없다"
    check_ms=$(ct_now_ms)
    # GET 목록을 표준 입력으로 redis-cli에 넣는다 (결과는 같은 순서, 없으면 빈 줄). 비밀번호는 VM 안 concert.conf에서
    # shellcheck disable=SC2016  # Redis VM에서 확장
    # 끝의 PING: 마지막 GET들이 빈 줄이면 $( )가 잘라 버리므로 PONG으로 끝을 표시하고 뗀다
    vals=$( { awk '{ print "GET hold:" $2 ":" $3 }' <<< "$rows"; echo PING; } \
      | ct_ssh "$master" 'sudo bash -c '\''export REDISCLI_AUTH=$(awk "/^requirepass /{print \$2}" /etc/redis/concert.conf); exec redis-cli --no-auth-warning'\''' \
      | tr -d '\r')
    [ "${vals##*$'\n'}" = PONG ] || die "redis-cli 결과 끝이 PONG이 아니다 (인증·접속 확인)"
    vals=${vals%$'\n'PONG}
    [ "$(wc -l <<< "$rows")" = "$(wc -l <<< "$vals")" ] || die "redis-cli 결과 줄 수가 다르다"
    echo "Redis 마스터 $master, 대조 시각 $check_ms, TTL ${ttl}s"
    paste -d ' ' <(echo "$rows") <(echo "$vals") | awk -v now="$check_ms" -v ttl="$ttl" '
      { n++ }
      now - $1 > (ttl - 10) * 1000 { old++; next }
      $5 == $4 { ok++; next }
      { lost++; if (!first) first = $1; last = $1; if (lost <= 10) list = list " " $2 ":" $3 }
      END {
        printf "선점 성공 %d건: 대조 %d건 중 있음 %d건, 없음(손실) %d건, TTL 근처라 뺌 %d건\n", n, ok + lost, ok, lost, old
        if (lost) printf "  손실 시각 폭: %s ~ %s (%d ms)\n  공연:좌석 앞 10개:%s\n", first, last, last - first, list
      }'
    ;;
  *) die "사용: start|stop|fetch|verify|verify-holds <ID> …" ;;
esac
