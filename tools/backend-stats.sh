#!/usr/bin/env bash
# 측정 중 DB·Redis 상태를 1초 간격으로 모은다 (4단계 지시서 3-4 병목 구분). Windows Git Bash에서 실행한다.
#
# 사용: tools/backend-stats.sh start <이름> [초]   db-1·redis-1에서 수집 시작 (기본 1800초, 최대 7200초 뒤 스스로 종료)
#       tools/backend-stats.sh stop <이름>          수집 종료
#       tools/backend-stats.sh fetch <이름>         결과를 tools/results/stats/<이름>.{db,redis}.csv로 받고 요약
#
#   db-1    pg_stat_activity 앱 연결 상태별 수(active·idle·idle in tx·락 대기), 트랜잭션 commit·rollback 누계, deadlock
#   redis-1 INFO: connected·blocked clients, 메모리, ops/s, 명령 누계, 거절 연결, 만료·축출 키, hit·miss
# CPU·메모리·네트워크는 node exporter(Grafana)로 본다. 이름은 테스트 ID와 맞춘다 (예: s2-L2-1).
# VM 쪽 동작은 backend-stats-remote.sh (root로 실행, 결과 /var/tmp/ct-stats/).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
remote="$here/backend-stats-remote.sh"
out_dir="$here/results/stats"
declare -A role=([db-1]=db [redis-1]=redis)

die() { echo "backend-stats: $*" >&2; exit 2; }

cmd_start() {
  local name="$1" dur="$2" vm
  if ! [[ "$dur" =~ ^[0-9]+$ ]] || [ "$dur" -lt 10 ] || [ "$dur" -gt 7200 ]; then die "초는 10~7200"; fi
  for vm in db-1 redis-1; do
    ct_ssh "$vm" "test ! -e /var/tmp/ct-stats/$name.csv" || die "$vm에 이미 결과가 있다: /var/tmp/ct-stats/$name.csv"
  done
  for vm in db-1 redis-1; do
    ct_scp_to "$vm" "$remote" backend-stats-remote.sh
    ct_ssh "$vm" "sudo setsid nohup bash ~/backend-stats-remote.sh loop ${role[$vm]} $name $dur < /dev/null > /dev/null 2>&1 &"
  done
  sleep 3
  for vm in db-1 redis-1; do
    echo "$vm: $(ct_ssh "$vm" "wc -l < /var/tmp/ct-stats/$name.csv" | tr -d '\r')줄 (헤더 포함)"
  done
  echo "수집 시작: $name (${dur}초 뒤 자동 종료, 먼저 끝내려면 stop)"
}

cmd_stop() {
  local name="$1" vm
  for vm in db-1 redis-1; do
    echo "$vm: $(ct_ssh "$vm" "sudo bash ~/backend-stats-remote.sh stop $name" | tr -d '\r')"
  done
}

cmd_fetch() {
  local name="$1" vm f
  mkdir -p "$out_dir"
  for vm in db-1 redis-1; do
    f="$out_dir/$name.${role[$vm]}.csv"
    ct_ssh "$vm" "cat /var/tmp/ct-stats/$name.csv" | tr -d '\r' > "$f"
    echo "$f"
  done
  PYTHONIOENCODING=utf-8 python - "$out_dir/$name.db.csv" "$out_dir/$name.redis.csv" << 'PY'
import csv, sys

def rows(p):
    return [r for r in csv.DictReader(open(p, encoding="utf-8")) if r["ts_ms"] and "err" not in r.values()]

def num(r, k):
    try:
        return float(r[k])
    except (ValueError, KeyError):
        return None

def span(rs):
    return (int(rs[-1]["ts_ms"]) - int(rs[0]["ts_ms"])) / 1000 if len(rs) > 1 else 0

db = rows(sys.argv[1])
if db:
    mx = {k: max(num(r, k) or 0 for r in db) for k in ("conn_total", "active", "idle_in_tx", "lock_wait")}
    dt = span(db)
    tps = (num(db[-1], "xact_commit") - num(db[0], "xact_commit")) / dt if dt else 0
    rb = num(db[-1], "xact_rollback") - num(db[0], "xact_rollback")
    dl = num(db[-1], "deadlocks") - num(db[0], "deadlocks")
    print(f"db-1: {len(db)}행 {dt:.0f}초, 연결 최대 {mx['conn_total']:.0f} (active 최대 {mx['active']:.0f}, "
          f"idle in tx 최대 {mx['idle_in_tx']:.0f}, 락 대기 최대 {mx['lock_wait']:.0f}), commit 평균 {tps:.1f}/s, "
          f"rollback {rb:.0f}, deadlock {dl:.0f}")
rd = rows(sys.argv[2])
if rd:
    dt = span(rd)
    cmds = (num(rd[-1], "total_commands_processed") - num(rd[0], "total_commands_processed")) / dt if dt else 0
    print(f"redis-1: {len(rd)}행 {dt:.0f}초, clients 최대 {max(num(r, 'connected_clients') or 0 for r in rd):.0f}, "
          f"blocked 최대 {max(num(r, 'blocked_clients') or 0 for r in rd):.0f}, "
          f"ops/s 최대 {max(num(r, 'instantaneous_ops_per_sec') or 0 for r in rd):.0f} (평균 명령 {cmds:.0f}/s), "
          f"거절 연결 {num(rd[-1], 'rejected_connections') - num(rd[0], 'rejected_connections'):.0f}, "
          f"축출 {num(rd[-1], 'evicted_keys') - num(rd[0], 'evicted_keys'):.0f}")
PY
}

sub="${1:-}"
name="${2:-}"
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || die "사용: start <이름> [초] | stop <이름> | fetch <이름>  (이름은 영문·숫자·._-)"
ct_load
case "$sub" in
  start) cmd_start "$name" "${3:-1800}" ;;
  stop) cmd_stop "$name" ;;
  fetch) cmd_fetch "$name" ;;
  *) die "사용: start <이름> [초] | stop <이름> | fetch <이름>" ;;
esac
