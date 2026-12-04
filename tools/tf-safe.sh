#!/usr/bin/env bash
# 사람이 직접 실행하는 terraform 명령용 안전 래퍼 (WSL에서 실행).
#
# 사용: tools/tf-safe.sh <작업 디렉터리> <terraform 하위 명령> [인자...]
# 예:   tools/tf-safe.sh terraform/spike plan -out=spike.tfplan
#       tools/tf-safe.sh terraform/spike plan -destroy -out=destroy.tfplan
#       time tools/tf-safe.sh terraform/spike apply destroy.tfplan
#       tools/tf-safe.sh terraform/spike output
#
# 지키는 것
#   1) 모든 출력(표준 출력·오류)에서 apiKey=/signature= 값과 tfvars의 키·시크릿 원문을 가린다.
#      CloudStack provider는 요청이 실패하면 오류 메시지에 요청 URL(apiKey 평문)을 출력한다.
#   2) apply는 "<이름>.tfplan" 저장된 plan 파일 하나만 허용한다 (사람이 확인한 plan만 적용).
#      -auto-approve, destroy, import, taint 등은 거부한다. 삭제는 plan -destroy -out=... 후 apply로 한다.
#   3) API를 부르는 명령(plan·apply·refresh) 전에 API 호스트 IPv4 DNS 조회를 점검하고,
#      실패하거나 3초를 넘기면 terraform을 실행하지 않는다 (2026-12-02 WSL DNS 지연으로 destroy 전체 실패 이력).
#   4) apply는 시작·끝 시각(epoch ms)·rc·걸린 초·결과 줄을 tools/results/tf-apply.log에 남긴다 (2026-12-05, 재구축 시간 근거).
#      `time`을 앞에 붙이지 않아도 된다
set -uo pipefail

dir="${1:?작업 디렉터리 (예: terraform/spike)}"
sub="${2:?terraform 하위 명령}"
shift 2
here="$(cd "$(dirname "$0")" && pwd)"
tfvars="$dir/terraform.tfvars"

die() { echo "tf-safe: $*" >&2; exit 2; }

for a in "$@"; do
  case "$a" in
    -auto-approve|-auto-approve=*) die "-auto-approve는 허용하지 않는다" ;;
  esac
done

case "$sub" in
  init|validate|fmt|providers|version|output|show|graph) needs_api=0 ;;
  plan) needs_api=1 ;;
  state)
    case "${1:-}" in list|show) needs_api=0 ;; *) die "state는 list·show만 허용한다" ;; esac ;;
  apply)
    [ "$#" -eq 1 ] || die "apply는 저장된 plan 파일 하나만 인자로 받는다 (예: apply spike.tfplan)"
    [[ "$1" =~ ^[A-Za-z0-9._-]+\.tfplan$ ]] || die "plan 파일 이름은 '<이름>.tfplan' 형식이어야 한다: $1"
    [ -f "$dir/$1" ] || die "plan 파일이 없다: $dir/$1"
    set -- -input=false "$1"
    needs_api=1 ;;
  *) die "'$sub'는 허용하지 않는다 (destroy는 'plan -destroy -out=<이름>.tfplan' 후 apply)" ;;
esac

# API 호스트 IPv4 DNS 사전 점검 (호스트 이름은 출력하지 않는다)
if [ "$needs_api" -eq 1 ] && [ -f "$tfvars" ]; then
  host=$(sed -nE 's#^\s*api_url\s*=\s*"https://([^/:"]+).*#\1#p' "$tfvars")
  if [ -n "$host" ]; then
    s=$(date +%s%3N)
    if ! timeout 3 getent ahostsv4 "$host" > /dev/null 2>&1; then
      die "API 호스트 IPv4 DNS 조회 실패 또는 3초 초과 ($(( $(date +%s%3N) - s ))ms). VPN·WSL DNS를 확인한 뒤 다시 실행한다. terraform은 실행하지 않았다"
    fi
    if grep -q "spike-pin" /etc/hosts 2>/dev/null; then
      # IPv4 고정(tools/wsl-pin-api-host.sh) 상태: 고정 IP가 Windows DNS 결과와 같은지 확인, 다르면 실행하지 않는다
      bash "$here/wsl-pin-api-host.sh" verify "$tfvars" > /dev/null 2>&1 \
        || die "/etc/hosts의 API 호스트 고정 IP가 Windows DNS 결과와 다르다 (API IP 변경 가능성). tools/wsl-pin-api-host.sh verify로 확인. terraform은 실행하지 않았다"
    else
      # 고정하지 않은 상태: IPv6(AAAA) 지연은 provider(Go) DNS timeout 원인이 될 수 있어 경고 (2026-12-02 약 10초 지연 관측)
      s6=$(date +%s%3N)
      if ! timeout 3 getent ahostsv6 "$host" > /dev/null 2>&1 && [ $(( $(date +%s%3N) - s6 )) -ge 2900 ]; then
        echo "tf-safe: 경고 — API 호스트 IPv6(AAAA) DNS 조회가 3초를 넘김. provider가 'i/o timeout'으로 실패할 수 있다. 해결: tools/wsl-pin-api-host.sh show → apply" >&2
      fi
    fi
  fi
fi

# 색상 코드가 가림 처리 패턴을 끊지 않도록 -no-color
case "$sub" in
  plan|apply|show|output|state|validate|init|providers) color=(-no-color) ;;
  *) color=() ;;
esac
if [ "$sub" = state ]; then
  cmd=(terraform state "$1" "${color[@]}" "${@:2}")
else
  cmd=(terraform "$sub" "${color[@]}" "$@")
fi

# 가림 필터: tfvars의 키·시크릿 원문(+URL 인코딩)과 apiKey=/signature= 쿼리 값을 줄 단위로 바꾼다
redact_py='
import re, sys, urllib.parse
secrets = []
try:
    t = open(sys.argv[1], encoding="utf-8").read()
    for n in ("api_key", "secret_key"):
        m = re.search(r"^\s*%s\s*=\s*\"([^\"]+)\"" % n, t, re.M)
        if m: secrets += [m.group(1), urllib.parse.quote(m.group(1), safe="")]
    del t
except OSError:
    pass
pat = re.compile(r"(?i)([?&](apikey|signature)=)[^&\"\x27 ]+")
for line in sys.stdin:
    for s in secrets:
        line = line.replace(s, "<REDACTED>")
    sys.stdout.write(pat.sub(r"\1<REDACTED>", line)); sys.stdout.flush()
'

if [ "$sub" != apply ]; then
  (cd "$dir" && "${cmd[@]}") 2>&1 | python3 -u -c "$redact_py" "$tfvars"
  exit "${PIPESTATUS[0]}"
fi

# apply는 시작·끝 시각을 남긴다 (5B 검토 반영, 2026-12-05: 재구축 시간을 거꾸로 추정하지 않게).
# 기록: tools/results/tf-apply.log (gitignore). 한 줄씩: ISO 시각, epoch ms, start|end, 디렉터리 이름·plan 파일·rc·초·결과 줄
# 결과 줄("Apply complete! Resources: …")은 가림 필터를 거친 출력에서 고른다. 시크릿·IP는 남기지 않는다.
alog="$here/results/tf-apply.log"
mkdir -p "$here/results"
plan_file="${*: -1}"
t0=$(date +%s%3N)
echo "$(date --iso-8601=seconds) $t0 start dir=$(basename "$dir") plan=$plan_file" | tee -a "$alog" >&2
summary=$(mktemp)
(cd "$dir" && "${cmd[@]}") 2>&1 | python3 -u -c "$redact_py" "$tfvars" | tee "$summary"
rc="${PIPESTATUS[0]}"
t1=$(date +%s%3N)
result=$(grep -E '^(Apply complete!|Error:)' "$summary" | head -1 | tr -d '\r')
rm -f "$summary"
echo "$(date --iso-8601=seconds) $t1 end dir=$(basename "$dir") plan=$plan_file rc=$rc seconds=$(( (t1 - t0) / 1000 )) result=\"${result:-?}\"" | tee -a "$alog" >&2
exit "$rc"
