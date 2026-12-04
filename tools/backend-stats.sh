#!/usr/bin/env bash
# 측정 중 DB·Redis 상태를 1초 간격으로 모은다 (4단계 지시서 3-4 병목 구분). Windows Git Bash에서 실행한다.
#
# 사용: tools/backend-stats.sh start <이름> [초]   DB·Redis VM에서 수집 시작 (기본 1800초, 최대 7200초 뒤 스스로 종료)
#       tools/backend-stats.sh stop <이름>          수집 종료
#       tools/backend-stats.sh fetch <이름>         결과를 tools/results/stats/<이름>.<vm>.csv로 받고 요약
#
#   db-1·db-2       pg_stat_activity 앱 연결 상태별 수(active·idle·idle in tx·락 대기), 트랜잭션 commit·rollback 누계,
#                   deadlock, in_recovery(t = 복제본)
#   redis-1·redis-2 INFO: role(master/slave), connected·blocked clients, 메모리, ops/s, 명령 누계, 거절 연결, 만료·축출 키, hit·miss
# 대상은 output에 있는 VM 중 위 넷이다 (5A 이전 구성이면 db-1·redis-1만). 5B 검토 반영(2026-12-05): 예전에는 db-1·redis-1
# 고정이라 페일오버 뒤에는 복제본을 쟀다. 지금은 모두 재고, 각 줄의 역할 열로 그 순간의 마스터·프라이머리를 가린다.
# 파일 이름이 <이름>.{db,redis}.csv(5A까지)에서 <이름>.<vm>.csv로 바뀌었다.
# stop·fetch는 닿지 않는 VM(장애 주입으로 정지 등)을 경고하고 넘어간다. start는 모든 대상에 닿아야 시작한다.
# CPU·메모리·네트워크는 node exporter(Grafana)로 본다. 이름은 테스트 ID와 맞춘다 (예: s2-L2-1).
# VM 쪽 동작은 backend-stats-remote.sh (root로 실행, 결과 /var/tmp/ct-stats/).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
remote="$here/backend-stats-remote.sh"
out_dir="$here/results/stats"
declare -A role=([db-1]=db [db-2]=db [redis-1]=redis [redis-2]=redis)
vms=()

die() { echo "backend-stats: $*" >&2; exit 2; }

cmd_start() {
  local name="$1" dur="$2" vm
  if ! [[ "$dur" =~ ^[0-9]+$ ]] || [ "$dur" -lt 10 ] || [ "$dur" -gt 7200 ]; then die "초는 10~7200"; fi
  for vm in "${vms[@]}"; do
    ct_ssh "$vm" "test ! -e /var/tmp/ct-stats/$name.csv" || die "$vm에 이미 결과가 있거나 접속 실패: /var/tmp/ct-stats/$name.csv"
  done
  for vm in "${vms[@]}"; do
    ct_scp_to "$vm" "$remote" backend-stats-remote.sh
    ct_ssh "$vm" "sudo setsid nohup bash ~/backend-stats-remote.sh loop ${role[$vm]} $name $dur < /dev/null > /dev/null 2>&1 &"
  done
  sleep 3
  for vm in "${vms[@]}"; do
    echo "$vm: $(ct_ssh "$vm" "wc -l < /var/tmp/ct-stats/$name.csv" | tr -d '\r')줄 (헤더 포함)"
  done
  echo "수집 시작: $name (${dur}초 뒤 자동 종료, 먼저 끝내려면 stop)"
}

cmd_stop() {
  local name="$1" vm r
  for vm in "${vms[@]}"; do
    r=$(ct_ssh "$vm" "sudo bash ~/backend-stats-remote.sh stop $name" | tr -d '\r') || r="접속 실패 (건너뜀)"
    echo "$vm: $r"
  done
}

cmd_fetch() {
  local name="$1" vm f got=()
  mkdir -p "$out_dir"
  for vm in "${vms[@]}"; do
    f="$out_dir/$name.$vm.csv"
    if ct_ssh "$vm" "cat /var/tmp/ct-stats/$name.csv" | tr -d '\r' > "$f.part" && [ -s "$f.part" ]; then
      mv "$f.part" "$f"
      echo "$f"
      got+=("$vm=$f")
    else
      rm -f "$f.part"
      echo "$vm: 받지 못함 (접속 실패이거나 결과 없음, 건너뜀)" >&2
    fi
  done
  [ "${#got[@]}" -gt 0 ] || die "받은 결과가 없다"
  PYTHONIOENCODING=utf-8 python - "${got[@]}" << 'PY'
import csv, sys
from collections import Counter

def rows(p):
    return [r for r in csv.DictReader(open(p, encoding="utf-8")) if r["ts_ms"] and "err" not in r.values()]

def num(r, k):
    try:
        return float(r[k])
    except (ValueError, KeyError, TypeError):
        return None

def diff(rs, k):
    return (num(rs[-1], k) or 0) - (num(rs[0], k) or 0)

def span(rs):
    return (int(rs[-1]["ts_ms"]) - int(rs[0]["ts_ms"])) / 1000 if len(rs) > 1 else 0

def roles(rs, k):
    # 역할 열(5B 이후)의 값별 행 수와 바뀐 횟수. 옛 파일에는 열이 없다
    if k not in rs[0]:
        return ""
    seq = [r[k] for r in rs]
    ch = sum(1 for a, b in zip(seq, seq[1:]) if a != b)
    c = Counter(seq)
    return f" [{k}: " + ", ".join(f"{v or '?'} {n}행" for v, n in c.items()) + f", 바뀜 {ch}회]"

for arg in sys.argv[1:]:
    vm, path = arg.split("=", 1)
    rs = rows(path)
    if not rs:
        print(f"{vm}: 행 없음")
        continue
    dt = span(rs)
    if vm.startswith("db-"):
        mx = {k: max(num(r, k) or 0 for r in rs) for k in ("conn_total", "active", "idle_in_tx", "lock_wait")}
        tps = diff(rs, "xact_commit") / dt if dt else 0
        print(f"{vm}: {len(rs)}행 {dt:.0f}초, 연결 최대 {mx['conn_total']:.0f} (active 최대 {mx['active']:.0f}, "
              f"idle in tx 최대 {mx['idle_in_tx']:.0f}, 락 대기 최대 {mx['lock_wait']:.0f}), commit 평균 {tps:.1f}/s, "
              f"rollback {diff(rs, 'xact_rollback'):.0f}, deadlock {diff(rs, 'deadlocks'):.0f}" + roles(rs, "in_recovery"))
    else:
        cmds = diff(rs, "total_commands_processed") / dt if dt else 0
        print(f"{vm}: {len(rs)}행 {dt:.0f}초, clients 최대 {max(num(r, 'connected_clients') or 0 for r in rs):.0f}, "
              f"blocked 최대 {max(num(r, 'blocked_clients') or 0 for r in rs):.0f}, "
              f"ops/s 최대 {max(num(r, 'instantaneous_ops_per_sec') or 0 for r in rs):.0f} (평균 명령 {cmds:.0f}/s), "
              f"거절 연결 {diff(rs, 'rejected_connections'):.0f}, 축출 {diff(rs, 'evicted_keys'):.0f}" + roles(rs, "role"))
PY
}

sub="${1:-}"
name="${2:-}"
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || die "사용: start <이름> [초] | stop <이름> | fetch <이름>  (이름은 영문·숫자·._-)"
ct_load
for vm in db-1 db-2 redis-1 redis-2; do
  if [ -n "${CT_PORT[$vm]:-}" ]; then vms+=("$vm"); fi
done
[ "${#vms[@]}" -gt 0 ] || die "DB·Redis VM이 output에 없다"
case "$sub" in
  start) cmd_start "$name" "${3:-1800}" ;;
  stop) cmd_stop "$name" ;;
  fetch) cmd_fetch "$name" ;;
  *) die "사용: start <이름> [초] | stop <이름> | fetch <이름>" ;;
esac
