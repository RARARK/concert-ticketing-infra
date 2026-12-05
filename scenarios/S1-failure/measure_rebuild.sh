#!/usr/bin/env bash
# E: 재구축 시간 측정. apply(plan 파일 적용) 시작부터 HTTP 최초 성공, 모든 백엔드 준비 완료까지 잰다.
# Windows Git Bash에서 실행한다 (VM 접속은 Windows에서만 되고, Terraform은 WSL에서 실행하기 때문).
#
# 사용: ./measure_rebuild.sh <이름> <기대 버전> [plan 파일=stage2.tfplan] [최대 대기초=900]
# 예:   ./measure_rebuild.sh e2-1 spike-0.2.0-7f53f9b
#       (기대 버전 = 앱 GET /의 version = app_image 태그. 1단계 Spike는 CT_TF_DIR=terraform/spike, spike.tfplan)
# 환경변수: PROBE_PATH (기본 /. 프론트를 켠 구성에서는 /api/version)
#           DATA_PATH  (기본 /api/concerts/1/seats = DB·Redis를 쓰는 경로. none이면 끔 — 자리표시자 앱)
#           DATA_STREAK 데이터 경로 준비로 볼 연속 성공 횟수 (기본 10)
#           DATA_MODE  seats(기본) | queue. queue = 대기열을 켠 구성용 (2026-12-05 추가):
#                      좌석 조회는 입장하지 않은 요청에 403이라 준비 판정이 끝나지 않는다. 대신 한 번의 확인에서
#                      GET /api/concerts (요청마다 DB) → 200 과 GET /api/queue/1/status (고정 UUID, Redis Lua + 배치 DB)
#                      → 404 reason=not_in_queue 를 둘 다 받아야 성공으로 센다 (DATA_PATH는 쓰지 않음).
#                      주의: 상태 확인은 대기열 입장 처리 Lua를 1회 돌린다. 재구축 직후라 대기자가 없어 영향 없음
# 프론트를 켠 구성(지금 운영)에서는 PROBE_PATH=/api/version 이 필요하다 (/는 프론트로 가서 node가 없다)
# 예 (5B 이후 운영 구성): PROBE_PATH=/api/version DATA_MODE=queue ./measure_rebuild.sh s1-rebuild-1 0.2.1-de20d76 s1.tfplan
#
# 기록 (Windows 시계, epoch ms):
#   t0             apply 시작
#   t_apply_done   apply 종료 (Terraform 명령 기준)
#   t_first_ok     LB로 보낸 요청이 처음 HTTP 200
#   t_all_ready    web 전체가 기대 버전으로 한 번 이상 응답 (모든 백엔드 준비 완료)
#   t_first_data_ok  DATA_PATH가 LB로 처음 200 (DB·Redis까지 동작)
#   t_data_ready     DATA_PATH 연속 DATA_STREAK회 200이 시작된 시각 = 데이터 경로 준비 (RTO는 이 값으로 보고)
#                    좌석 응답에는 node가 없어 web별로 못 가른다. 가상 라우터 LB가 web을 번갈아 고르고
#                    DB가 준비 안 된 web은 503을 주므로, 연속 성공이면 모든 web이 준비된 것으로 본다
#                    (한 바퀴 = 버전 1 + 데이터 2회. 연속 10회 ≈ 5바퀴 ≈ 5초 이상 → web마다 데이터 요청 여러 번)
#   (2026-12-03 추가: e2-2에서 /api/version 최초 성공이 DB 스키마 준비보다 2.6초 일렀음)
# 결과: results/<이름>.rebuild.txt, results/<이름>.apply.log (apiKey/signature 가림),
#       전체 준비 후 VM별 구간표 tools/results/<이름>.timestamps.table.txt (기준 = t0)
# 2단계 변경 (2026-12-03): DATA_PATH(데이터 경로 준비 시각) 추가. 루트 terraform/, output private_ips의 web-* 개수, 구간표 자동 수집
set -uo pipefail

name="${1:?결과 이름}"
want_version="${2:?기대 버전 (예: spike-0.2.0)}"
plan="${3:-stage2.tfplan}"
max_wait_s="${4:-900}"
probe_path="${PROBE_PATH:-/}"
[[ "$probe_path" =~ ^/[A-Za-z0-9/_.-]*$ ]] || { echo "PROBE_PATH 형식 오류" >&2; exit 2; }
data_path="${DATA_PATH:-/api/concerts/1/seats}"
[ "$data_path" = none ] || [[ "$data_path" =~ ^/[A-Za-z0-9/_.-]*$ ]] || { echo "DATA_PATH 형식 오류" >&2; exit 2; }
data_streak="${DATA_STREAK:-10}"
data_mode="${DATA_MODE:-seats}"
case "$data_mode" in seats | queue) ;; *) echo "DATA_MODE는 seats|queue" >&2; exit 2 ;; esac
# queue 모드의 고정 사용자 (줄 서지 않는 확인 전용 UUID)
probe_user="00000000-0000-4000-8000-00000000c0de"
[[ "$data_streak" =~ ^[1-9][0-9]?$ ]] || { echo "DATA_STREAK는 1~99" >&2; exit 2; }
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../tools/ct-env.sh"
wsl_dir="$CT_WSL_REPO/$CT_TF_DIR"
out="$here/results"
mkdir -p "$out"

now_ms() { python -c "import time; print(int(time.time()*1000))"; }
redact() { sed -E 's/([?&](apiKey|apikey|signature)=)[^&" ]+/\1<REDACTED>/g'; }
# terraform은 tools/tf-safe.sh로만 부른다 (출력 가림, plan 파일만 apply, API 호출 전 DNS 점검)
tf() { ct_tf "$@"; }

# 사람이 확인한 "저장된 plan 파일"만 적용한다: -auto-approve 없음, 내부에서 plan을 만들지 않음.
# plan 인자가 bash -c 문자열에 들어가므로 옵션(-auto-approve 등)이 끼어들지 못하게 파일 이름 형식만 허용한다.
if ! [[ "$plan" =~ ^[A-Za-z0-9._-]+\.tfplan$ ]] || [[ "$plan" == -* ]]; then
  echo "plan 인자는 '<이름>.tfplan' 형식의 파일 이름이어야 한다: $plan" >&2; exit 2
fi
# 적용 전 점검: plan 파일이 있고 Terraform이 plan으로 읽을 수 있는지 (읽기만 함)
if ! tf show "$plan" > /dev/null 2>&1; then
  echo "저장된 plan 파일을 읽을 수 없다: $wsl_dir/$plan (먼저 plan을 만들고 확인할 것)" >&2; exit 2
fi

t0=$(now_ms)
echo "[$name] apply 시작: $plan"
tf apply "$plan" 2>&1 | redact | tee "$out/$name.apply.log"
rc=${PIPESTATUS[0]}
t_apply_done=$(now_ms)
echo "[$name] apply 종료 exit=$rc ($(( (t_apply_done - t0) / 1000 ))s)"
[ "$rc" -ne 0 ] && { echo "apply 실패: 측정 중단" >&2; exit "$rc"; }

ct_load || { echo "output 읽기 실패" >&2; exit 1; }
lb_ip="$CT_LB_IP"
web_count=$(wc -w <<< "$CT_WEBS")
echo "[$name] 새 LB IP 확인, web ${web_count}대. 1초 간격으로 http://<lb>$probe_path 확인"

t_first_ok=""; t_all_ready=""; declare -A seen=()
t_first_data_ok=""; t_data_ready=""; streak=0; streak_start=""
[ "$data_path" = none ] && t_data_ready=skip
deadline=$(( t_apply_done + max_wait_s * 1000 ))
while [ "$(now_ms)" -lt "$deadline" ]; do
  body=$(curl.exe -s -m 2 "http://$lb_ip$probe_path" 2>/dev/null || true)
  ts=$(now_ms)
  node=$(printf '%s' "$body" | sed -n 's/.*"node":"\([^"]*\)".*/\1/p')
  ver=$(printf '%s' "$body" | sed -n 's/.*"version":"\([^"]*\)".*/\1/p')
  if [ -n "$node" ]; then
    [ -z "$t_first_ok" ] && { t_first_ok=$ts; echo "[$name] HTTP 최초 성공: +$(( (ts - t0) / 1000 ))s ($node, $ver)"; }
    if [ "$ver" = "$want_version" ] && [ -z "${seen[$node]:-}" ]; then
      seen[$node]=$ts; echo "[$name] $node 준비: +$(( (ts - t0) / 1000 ))s"
    fi
    if [ -z "$t_all_ready" ] && [ "${#seen[@]}" -ge "$web_count" ]; then t_all_ready=$ts; echo "[$name] 모든 web 준비: +$(( (ts - t0) / 1000 ))s"; fi
  fi
  # 한 바퀴에 요청을 홀수(버전 1 + 데이터 2)로 보낸다: 가상 라우터 LB가 요청마다 web을 번갈아 고르면
  # 짝수일 때 버전 확인과 데이터 확인이 늘 서로 다른 한 web으로만 간다 (2026-12-03 시험 실행에서 확인)
  for _ in 1 2; do
    [ -n "$t_data_ready" ] && break
    if [ "$data_mode" = queue ]; then
      c1=$(curl.exe -s -o /dev/null -w '%{http_code}' -m 2 "http://$lb_ip/api/concerts" 2>/dev/null || true)
      b2=$(curl.exe -s -m 2 -H "X-User-Id: $probe_user" -w '\n%{http_code}' "http://$lb_ip/api/queue/1/status" 2>/dev/null || true)
      code=fail
      [ "$c1" = 200 ] && [ "${b2##*$'\n'}" = 404 ] && [[ "$b2" == *not_in_queue* ]] && code=200
    else
      code=$(curl.exe -s -o /dev/null -w '%{http_code}' -m 2 "http://$lb_ip$data_path" 2>/dev/null || true)
    fi
    tsd=$(now_ms)
    if [ "$code" = 200 ]; then
      [ -z "$t_first_data_ok" ] && { t_first_data_ok=$tsd; echo "[$name] 데이터 경로 최초 200: +$(( (tsd - t0) / 1000 ))s"; }
      [ "$streak" -eq 0 ] && streak_start=$tsd
      streak=$((streak + 1))
      [ "$streak" -ge "$data_streak" ] && { t_data_ready=$streak_start; echo "[$name] 데이터 경로 준비(연속 ${data_streak}회 시작): +$(( (streak_start - t0) / 1000 ))s"; }
    else
      streak=0
    fi
  done
  [ -n "$t_all_ready" ] && [ -n "$t_data_ready" ] && break
  sleep 1
done

{
  echo "name=$name version=$want_version web_count=$web_count"
  echo "t0=$t0"
  echo "t_apply_done=$t_apply_done apply_s=$(python -c "print(round(($t_apply_done-$t0)/1000,1))")"
  if [ -n "$t_first_ok" ]; then
    echo "t_first_ok=$t_first_ok first_ok_s=$(python -c "print(round(($t_first_ok-$t0)/1000,1))") after_apply_s=$(python -c "print(round(($t_first_ok-$t_apply_done)/1000,1))")"
  else echo "t_first_ok= (시간 내 성공 없음)"; fi
  if [ -n "$t_all_ready" ]; then
    echo "t_all_ready=$t_all_ready all_ready_s=$(python -c "print(round(($t_all_ready-$t0)/1000,1))") after_apply_s=$(python -c "print(round(($t_all_ready-$t_apply_done)/1000,1))")"
  else echo "t_all_ready= (시간 내 전체 준비 안 됨, 확인된 노드 ${#seen[@]}/$web_count)"; fi
  if [ "$t_data_ready" = skip ]; then echo "data_path=none (측정 안 함)"
  else
    if [ "$data_mode" = queue ]; then echo "data_mode=queue (/api/concerts 200 + /api/queue/1/status 404 not_in_queue) data_streak=$data_streak"
    else echo "data_path=$data_path data_streak=$data_streak"; fi
    if [ -n "$t_first_data_ok" ]; then
      echo "t_first_data_ok=$t_first_data_ok first_data_ok_s=$(python -c "print(round(($t_first_data_ok-$t0)/1000,1))") after_apply_s=$(python -c "print(round(($t_first_data_ok-$t_apply_done)/1000,1))")"
    else echo "t_first_data_ok= (시간 내 200 없음)"; fi
    if [ -n "$t_data_ready" ]; then
      echo "t_data_ready=$t_data_ready data_ready_s=$(python -c "print(round(($t_data_ready-$t0)/1000,1))") after_apply_s=$(python -c "print(round(($t_data_ready-$t_apply_done)/1000,1))")"
    else echo "t_data_ready= (시간 내 연속 ${data_streak}회 없음)"; fi
  fi
} | tee "$out/$name.rebuild.txt"

if [ -n "$t_all_ready" ]; then
  echo "[$name] VM별 구간표 수집 (기준 t0)"
  bash "$here/../../tools/collect-timestamps.sh" "$name" "$t0" || echo "구간표 수집 실패 (나중에 tools/collect-timestamps.sh $name $t0)"
fi
