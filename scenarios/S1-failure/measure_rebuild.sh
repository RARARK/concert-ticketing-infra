#!/usr/bin/env bash
# E: 재구축 시간 측정. apply(plan 파일 적용) 시작부터 HTTP 최초 성공, 모든 백엔드 준비 완료까지 잰다.
# Windows Git Bash에서 실행한다 (VM 접속은 Windows에서만 되고, Terraform은 WSL에서 실행하기 때문).
#
# 사용: ./measure_rebuild.sh <이름> <기대 버전> [plan 파일=stage2.tfplan] [최대 대기초=900]
# 예:   ./measure_rebuild.sh e2-1 spike-0.2.0-7f53f9b
#       (기대 버전 = 앱 GET /의 version = app_image 태그. 1단계 Spike는 CT_TF_DIR=terraform/spike, spike.tfplan)
# 환경변수: PROBE_PATH (기본 /. 프론트를 켠 구성에서는 /api/version)
#
# 기록 (Windows 시계, epoch ms):
#   t0             apply 시작
#   t_apply_done   apply 종료 (Terraform 명령 기준)
#   t_first_ok     LB로 보낸 요청이 처음 HTTP 200
#   t_all_ready    web 전체가 기대 버전으로 한 번 이상 응답 (모든 백엔드 준비 완료)
# 결과: results/<이름>.rebuild.txt, results/<이름>.apply.log (apiKey/signature 가림),
#       전체 준비 후 VM별 구간표 tools/results/<이름>.timestamps.table.txt (기준 = t0)
# 2단계 변경 (2026-12-03): 루트 terraform/, output private_ips의 web-* 개수, 구간표 자동 수집
set -uo pipefail

name="${1:?결과 이름}"
want_version="${2:?기대 버전 (예: spike-0.2.0)}"
plan="${3:-stage2.tfplan}"
max_wait_s="${4:-900}"
probe_path="${PROBE_PATH:-/}"
[[ "$probe_path" =~ ^/[A-Za-z0-9/_.-]*$ ]] || { echo "PROBE_PATH 형식 오류" >&2; exit 2; }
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
    if [ "${#seen[@]}" -ge "$web_count" ]; then t_all_ready=$ts; break; fi
  fi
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
} | tee "$out/$name.rebuild.txt"

if [ -n "$t_all_ready" ]; then
  echo "[$name] VM별 구간표 수집 (기준 t0)"
  bash "$here/../../tools/collect-timestamps.sh" "$name" "$t0" || echo "구간표 수집 실패 (나중에 tools/collect-timestamps.sh $name $t0)"
fi
