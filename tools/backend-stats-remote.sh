#!/bin/bash
# backend-stats.sh가 DB·Redis VM(5B: db-1·db-2·redis-1·redis-2)에 복사해 root로 실행하는 수집 루프 (4단계 지시서 3-4).
# 5B 검토 반영(2026-12-05): 각 줄에 그 순간의 역할을 남긴다 (db: in_recovery t/f, redis: role master/slave). 페일오버 시점을 CSV로 본다.
#   loop <db|redis> <이름> <초>   1초 간격으로 /var/tmp/ct-stats/<이름>.csv에 한 줄씩 (끝나면 스스로 종료)
#   stop <이름>                   루프 종료
# postgres exporter·redis exporter가 들어오기 전(2B)까지의 대체 수단. 수집 값에는 비밀번호·사용자 데이터가 없다.
# Redis 비밀번호는 /etc/redis/concert.conf(root만 읽음)에서 읽어 REDISCLI_AUTH로만 넘긴다 (명령줄·파일에 안 남김).
set -u
dir=/var/tmp/ct-stats
cmd="${1:?loop|stop}"
# loop은 3번째, stop은 2번째 인자가 이름
name="${3:-${2:-}}"
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "이름은 영문·숫자·._-만"; exit 2; }

case "$cmd" in
  stop)
    if [ -f "$dir/$name.pid" ] && kill "$(cat "$dir/$name.pid")" 2> /dev/null; then echo "stopped"; else echo "not running"; fi
    rm -f "$dir/$name.pid"
    exit 0
    ;;
  loop) ;;
  *) echo "알 수 없는 명령: $cmd"; exit 2 ;;
esac

role="$2" dur="$4"
[[ "$dur" =~ ^[0-9]{1,5}$ ]] || { echo "초는 숫자"; exit 2; }
install -d -m 0755 "$dir"
out="$dir/$name.csv"
echo $$ > "$dir/$name.pid"
trap 'rm -f "$dir/$name.pid"' EXIT
end=$((SECONDS + dur))

case "$role" in
  db)
    # 앱 연결(풀 web 2 × worker 2 × 5 = 20)의 상태별 수와 트랜잭션 누계. 이 psql 자신의 연결은 뺀다
    sql="SELECT (extract(epoch FROM clock_timestamp()) * 1000)::bigint,
      count(*), count(*) FILTER (WHERE state = 'active'), count(*) FILTER (WHERE state = 'idle'),
      count(*) FILTER (WHERE state LIKE 'idle in transaction%'), count(*) FILTER (WHERE wait_event_type = 'Lock'),
      (SELECT xact_commit FROM pg_stat_database WHERE datname = 'ticketing'),
      (SELECT xact_rollback FROM pg_stat_database WHERE datname = 'ticketing'),
      (SELECT deadlocks FROM pg_stat_database WHERE datname = 'ticketing'),
      pg_is_in_recovery()
      FROM pg_stat_activity WHERE datname = 'ticketing' AND pid <> pg_backend_pid();"
    echo "ts_ms,conn_total,active,idle,idle_in_tx,lock_wait,xact_commit,xact_rollback,deadlocks,in_recovery" > "$out"
    while [ "$SECONDS" -lt "$end" ]; do
      # 결과 파일은 root가 쓴다 (postgres는 쿼리만)
      # shellcheck disable=SC2024
      sudo -u postgres psql -d ticketing -At -F, -c "$sql" >> "$out" 2> /dev/null || echo "$(date +%s%3N),err,,,,,,,," >> "$out"
      sleep 1
    done
    ;;
  redis)
    REDISCLI_AUTH=$(awk '/^requirepass /{print $2}' /etc/redis/concert.conf)
    export REDISCLI_AUTH
    f="role connected_clients blocked_clients used_memory instantaneous_ops_per_sec total_commands_processed rejected_connections expired_keys evicted_keys keyspace_hits keyspace_misses"
    echo "ts_ms,${f// /,}" > "$out"
    while [ "$SECONDS" -lt "$end" ]; do
      redis-cli --no-auth-warning info 2> /dev/null | tr -d '\r' \
        | awk -F: -v ts="$(date +%s%3N)" -v f="$f" '
            { v[$1] = $2 }
            END { n = split(f, k, " "); line = ts; for (i = 1; i <= n; i++) line = line "," v[k[i]]; print line }' >> "$out"
      sleep 1
    done
    ;;
  *) echo "role은 db|redis"; exit 2 ;;
esac
