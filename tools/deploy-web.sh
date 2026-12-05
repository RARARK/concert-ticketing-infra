#!/usr/bin/env bash
# web 앱 한 대씩 교체 배포·플래그 변경·불일치 점검 (지시서 2-5, 결정 H). Windows Git Bash에서 실행한다.
#
# 사용:
#   tools/deploy-web.sh deploy <ghcr.io/…/concert-ticketing-app:태그> [--probe <이름>]
#       web-1부터 한 대씩: pull → 앱 컨테이너 교체(APP_VERSION=태그) → 로컬 /healthz 200 → HAProxy local UP
#       → HAProxy 경유 응답의 version·node 확인 → 다음 web. 한 대라도 실패하면 멈추고,
#       이미 바꾼 web을 모두 이전 이미지로 되돌린다. 전부 성공하면 terraform/app-image.auto.tfvars를 새 태그로 바꾼다
#       (커밋은 사람이 한다). --probe를 주면 배포 동안 loadgen에서 LB로 probe를 돌려 실패 수를 센다.
#   tools/deploy-web.sh flags KEY=VAL [KEY=VAL …] [--probe <이름>]
#       LOCK_MODE(none|redis) · CACHE_ENABLED(true|false) · QUEUE_ENABLED(true|false) · WEB_WORKERS(1~8)
#       · 시험용 PAYMENT_FAIL_RATE(0~1) · PAYMENT_DELAY_MS(0~9999) · HOLD_TTL_SECONDS(1~999)
#       · 대기열 QUEUE_CAPACITY(1~9999) · QUEUE_RATE_PER_SEC(1~999) · QUEUE_SESSION_SECONDS(1~9999) · QUEUE_POLL_SECONDS(1~60)
#       · S1 Redis 완화 REDIS_MASTER_CHECK_SECONDS(0~60, 0 = 끔)를
#       한 대씩 app.env에 쓰고 같은 이미지로 앱을 다시 만든다. Terraform 변수는 새로 만드는 web에만 적용되므로
#       실행 중인 web은 이것으로 바꾼다. 변경 기록: tools/results/flags.log
#   tools/deploy-web.sh check
#       web별 실행 중 이미지·플래그와 app-image.auto.tfvars를 비교하고, 플래그·DB 호스트·Sentinel 줄이 web끼리 같은지 본다.
#       다르면 종료 코드 1
#   tools/deploy-web.sh db-host <db-1|db-2> [--probe <이름>]
#       (5B 결정 5) DB 승격 뒤 모든 web의 DATABASE_URL 호스트를 바꾸고 한 대씩 drain 교체. 비밀번호는 VM 밖으로 나오지 않는다
#
# 환경변수 PROBE_PATH: probe 경로 (기본 /api/version. 프론트를 켜면 /는 HTML이라 응답한 web을 알 수 없다.
#   /api/version이 없는 자리표시자 앱(spike)은 PROBE_PATH=/)
# 롤백 = 이전 태그로 deploy를 다시 실행 (10주차 원칙).
# 교체 중 그 web의 요청은 그 web의 HAProxy가 backup(다른 web 앱)으로 넘긴다. 헬스체크만으로는 교체 순간(약 2초)을
# 못 잡아 실패·지연이 났으므로(s2-deploy-1) 교체 전에 local을 drain한다 (deploy-web-remote.sh, 결정 J) → --probe로 실측.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
remote="$here/deploy-web-remote.sh"
tfvars="$CT_REPO/terraform/app-image.auto.tfvars"
results="$here/results"
mkdir -p "$results"

probe_path="${PROBE_PATH:-/api/version}"
[[ "$probe_path" =~ ^/[A-Za-z0-9/_.-]*$ ]] || { echo "deploy-web: PROBE_PATH 형식 오류" >&2; exit 2; }
image_re='^ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+:[A-Za-z0-9_.-]+$'

die() { echo "deploy-web: $*" >&2; exit 2; }
rrun() { local vm="$1"; shift; ct_ssh "$vm" "sudo bash -s -- $*" < "$remote"; }
tfvars_image() { sed -n 's/^app_image *= *"\(.*\)"/\1/p' "$tfvars"; }
running_image() { rrun "$1" info | sed -n 's/^image=//p'; }

probe_name=""
probe_start() {
  [ -n "$probe_name" ] || return 0
  [[ "$probe_name" =~ ^[A-Za-z0-9._-]+$ ]] || die "probe 이름은 영문·숫자·._-만"
  ct_scp_to loadgen "$CT_REPO/scenarios/S1-failure/probe.sh" probe.sh
  ct_ssh loadgen "chmod +x ~/probe.sh; mkdir -p ~/results; test ! -e ~/results/$probe_name.csv" \
    || die "loadgen에 이미 결과가 있다: ~/results/$probe_name.csv"
  # 최대 15분. 배포가 끝나면 종료시킨다
  ct_ssh loadgen "nohup ~/probe.sh http://$CT_LB_IP$probe_path ~/results/$probe_name.csv 900 500 2 < /dev/null > ~/results/$probe_name.probe.log 2>&1 & echo \$! > ~/results/$probe_name.pid"
  echo "[probe] 시작: $probe_name (0.5초 간격, LB $probe_path). 기준 구간 10초"
  sleep 10
}
probe_stop() {
  [ -n "$probe_name" ] || return 0
  sleep 10
  ct_ssh loadgen "kill -TERM \$(cat ~/results/$probe_name.pid) 2>/dev/null; sleep 3; true"
  ct_scp_from loadgen "results/$probe_name.csv" "$results/$probe_name.csv"
  echo "[probe] 결과: $results/$probe_name.csv"
  PYTHONIOENCODING=utf-8 python - "$results/$probe_name.csv" "$1" "$2" <<'PY' | tee "$results/$probe_name.summary.txt"
import csv, sys
from collections import Counter
rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
t0, t1 = int(sys.argv[2]), int(sys.argv[3])
def summary(rs, label):
    fail = [r for r in rs if r["http_code"] != "200"]
    print(f"{label}: 요청 {len(rs)}, 실패 {len(fail)} "
          f"(코드 {dict(Counter(r['http_code'] + '/' + r['curl_exit'] for r in fail))}), "
          f"응답 web {dict(Counter(r['node'] for r in rs if r['node']))}")
summary([r for r in rows if int(r["sent_ms"]) < t0], "배포 전")
summary([r for r in rows if t0 <= int(r["sent_ms"]) <= t1], "배포 중")
summary([r for r in rows if int(r["sent_ms"]) > t1], "배포 후")
PY
}

# 한 대 교체: rrun recreate. 성공하면 0
recreate() {
  local vm="$1" image="$2"
  shift 2
  local line
  line=$(rrun "$vm" recreate "$image" "$@" 2>&1 | tail -1) || true
  echo "  $vm: $line"
  [[ "$line" == OK* ]]
}

cmd_deploy() {
  local image="$1" tag prev_tfvars vm done_vms=() t_start t_end
  [[ "$image" =~ $image_re ]] || die "이미지는 ghcr.io/<소문자 owner>/<이름>:<태그> 형식: $image"
  [[ "$image" == *:latest ]] && die "latest 태그는 쓰지 않는다"
  tag="${image##*:}"
  prev_tfvars=$(tfvars_image)
  declare -A prev=()
  for vm in $CT_WEBS; do prev[$vm]=$(running_image "$vm"); done
  echo "배포: $image (web: $CT_WEBS)"
  for vm in $CT_WEBS; do echo "  현재 $vm: ${prev[$vm]}"; done
  probe_start
  t_start=$(ct_now_ms)
  for vm in $CT_WEBS; do
    echo "[$vm] 교체 시작"
    if recreate "$vm" "$image" "APP_VERSION=$tag"; then
      done_vms+=("$vm")
    else
      echo "[$vm] 실패 → 중단, 되돌리기" >&2
      local rv
      for rv in "$vm" "${done_vms[@]}"; do
        recreate "$rv" "${prev[$rv]}" "APP_VERSION=${prev[$rv]##*:}" || echo "  $rv 되돌리기 실패: 수동 확인 필요" >&2
      done
      t_end=$(ct_now_ms); probe_stop "$t_start" "$t_end"
      echo "실패. app-image.auto.tfvars는 그대로 ($prev_tfvars)" >&2
      exit 1
    fi
  done
  t_end=$(ct_now_ms)
  echo "배포 완료: $(( (t_end - t_start) / 1000 ))초"
  probe_stop "$t_start" "$t_end"
  if [ "$prev_tfvars" != "$image" ]; then
    sed -i "s|^app_image *= *\".*\"|app_image      = \"$image\"|" "$tfvars"  # terraform fmt 정렬과 같게 (frontend_image 줄 기준)
    echo "app-image.auto.tfvars 갱신: $prev_tfvars → $image (커밋은 직접)"
  fi
}

cmd_flags() {
  local kv vm img
  [ "$#" -gt 0 ] || die "KEY=VAL이 필요하다"
  for kv in "$@"; do
    case "$kv" in
      LOCK_MODE=none | LOCK_MODE=redis) ;;
      CACHE_ENABLED=true | CACHE_ENABLED=false | QUEUE_ENABLED=true | QUEUE_ENABLED=false) ;;
      WEB_WORKERS=[1-8]) ;;
      # 시험용 (2026-12-03 추가: 402 화면 캡처, 4단계 테스트 타이머). 측정 뒤 기본값(0 / 300 / 300)으로 되돌린다
      PAYMENT_FAIL_RATE=*) [[ "${kv#*=}" =~ ^(0(\.[0-9]{1,3})?|1(\.0{1,3})?)$ ]] || die "PAYMENT_FAIL_RATE는 0~1: $kv" ;;
      PAYMENT_DELAY_MS=*) [[ "${kv#*=}" =~ ^[0-9]{1,4}$ ]] || die "PAYMENT_DELAY_MS는 0~9999: $kv" ;;
      HOLD_TTL_SECONDS=*) [[ "${kv#*=}" =~ ^[1-9][0-9]{0,2}$ ]] || die "HOLD_TTL_SECONDS는 1~999: $kv" ;;
      # 대기열 (5단계 지시서 3-4, 2026-12-03 추가). Sentinel 값(특히 비밀번호)은 여기로 받지 않는다: 명령줄에 남으므로
      # 2B에서 Terraform 시크릿 → cloud-init app.env로 넣는다
      QUEUE_CAPACITY=*) [[ "${kv#*=}" =~ ^[1-9][0-9]{0,3}$ ]] || die "QUEUE_CAPACITY는 1~9999: $kv" ;;
      QUEUE_RATE_PER_SEC=*) [[ "${kv#*=}" =~ ^[1-9][0-9]{0,2}$ ]] || die "QUEUE_RATE_PER_SEC는 1~999: $kv" ;;
      QUEUE_SESSION_SECONDS=*) [[ "${kv#*=}" =~ ^[1-9][0-9]{0,3}$ ]] || die "QUEUE_SESSION_SECONDS는 1~9999: $kv" ;;
      QUEUE_POLL_SECONDS=*) [[ "${kv#*=}" =~ ^([1-9]|[1-5][0-9]|60)$ ]] || die "QUEUE_POLL_SECONDS는 1~60: $kv" ;;
      # S1 Redis 페일오버 완화 C안 (앱 세션 결과 2-4, 2026-12-05 추가). 0 = 끔(기본, 배경 작업 없음), N = N초마다 Sentinel에 마스터 주소 확인.
      # 정수 0~60으로 가정했다: 앱 구현의 범위·형식이 다르면 맞춘다. 이 키를 모르는 이미지는 무시한다
      REDIS_MASTER_CHECK_SECONDS=*) [[ "${kv#*=}" =~ ^([0-9]|[1-5][0-9]|60)$ ]] || die "REDIS_MASTER_CHECK_SECONDS는 0~60: $kv" ;;
      *) die "허용하지 않는 값: $kv (LOCK_MODE none|redis, CACHE_ENABLED·QUEUE_ENABLED true|false, WEB_WORKERS 1~8, PAYMENT_FAIL_RATE 0~1, PAYMENT_DELAY_MS 0~9999, HOLD_TTL_SECONDS 1~999, QUEUE_CAPACITY 1~9999, QUEUE_RATE_PER_SEC 1~999, QUEUE_SESSION_SECONDS 1~9999, QUEUE_POLL_SECONDS 1~60, REDIS_MASTER_CHECK_SECONDS 0~60)" ;;
    esac
  done
  probe_start
  local t_start t_end
  t_start=$(ct_now_ms)
  for vm in $CT_WEBS; do
    img=$(running_image "$vm")
    echo "[$vm] 플래그 $* (이미지 그대로: $img)"
    recreate "$vm" "$img" "$@" || { echo "[$vm] 실패 → 중단. 앞 web은 이미 바뀌었을 수 있다: check로 확인" >&2; exit 1; }
    echo "$(date --iso-8601=seconds) $vm $*" >> "$results/flags.log"
  done
  t_end=$(ct_now_ms)
  probe_stop "$t_start" "$t_end"
  cmd_check || true
}

cmd_check() {
  local want vm info img rc=0 env first_env="" first_vm=""
  want=$(tfvars_image)
  echo "app-image.auto.tfvars: $want"
  for vm in $CT_WEBS; do
    info=$(rrun "$vm" info)
    img=$(sed -n 's/^image=//p' <<< "$info")
    printf '%-6s %s  %s\n' "$vm" "$( [ "$img" = "$want" ] && echo 일치 || echo 불일치)" \
      "$(tr '\n' ' ' <<< "$info")"
    [ "$img" = "$want" ] || rc=1
    # 플래그·DB 호스트·Sentinel 줄(KEY=VAL)이 web끼리 같은지 (5B 지시서 8절: 운영 값 두 web 일치)
    env=$(grep -E '^[A-Z_]+=' <<< "$info" | sort)
    if [ -z "$first_vm" ]; then
      first_vm="$vm" first_env="$env"
    elif [ "$env" != "$first_env" ]; then
      echo "  플래그 불일치: $first_vm ↔ $vm" >&2
      diff <(echo "$first_env") <(echo "$env") | sed 's/^/    /' >&2
      rc=1
    fi
  done
  [ "$rc" -eq 0 ] && echo "플래그: web 전체 일치"
  return "$rc"
}

# DB 승격 뒤 앱 전환 (5B 결정 5): 모든 web의 DATABASE_URL 호스트를 <db-1|db-2>의 사설 IP로 바꾸고 한 대씩 drain 교체한다.
# 비밀번호는 VM 안 app.env에서 그대로 두고 호스트만 바꾼다 (명령줄·출력에 비밀번호 없음). 승격 절차는 tools/db-promote.sh
cmd_db_host() {
  local target="$1" ip vm img t_start t_end
  [[ "$target" =~ ^db-[12]$ ]] || die "db-host <db-1|db-2>"
  ip="${CT_IP[$target]:-}"
  [ -n "$ip" ] || die "$target 사설 IP가 output에 없다 (db_replica_enabled?)"
  probe_start
  t_start=$(ct_now_ms)
  for vm in $CT_WEBS; do
    img=$(running_image "$vm")
    echo "[$vm] DB 호스트 → $target ($ip), 이미지 그대로: $img"
    recreate "$vm" "$img" "DB_HOST=$ip" || { echo "[$vm] 실패 → 중단. 앞 web은 이미 바뀌었을 수 있다: check로 확인" >&2; exit 1; }
    echo "$(date --iso-8601=seconds) $vm DB_HOST=$target($ip)" >> "$results/flags.log"
  done
  t_end=$(ct_now_ms)
  echo "DB 호스트 전환 완료: $(( (t_end - t_start) / 1000 ))초"
  probe_stop "$t_start" "$t_end"
  cmd_check || true
}

sub="${1:-}"
shift || true
args=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --probe) probe_name="${2:?--probe 이름}"; shift 2 ;;
    *) args+=("$1"); shift ;;
  esac
done
ct_load
case "$sub" in
  deploy) [ "${#args[@]}" -eq 1 ] || die "deploy <이미지:태그>"; cmd_deploy "${args[0]}" ;;
  flags) cmd_flags "${args[@]}" ;;
  check) cmd_check ;;
  db-host) [ "${#args[@]}" -eq 1 ] || die "db-host <db-1|db-2>"; cmd_db_host "${args[0]}" ;;
  *) die "사용: deploy <이미지:태그> | flags KEY=VAL… | check | db-host <db-1|db-2>  [--probe <이름>]" ;;
esac
