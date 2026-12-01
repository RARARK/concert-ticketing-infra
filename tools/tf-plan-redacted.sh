#!/usr/bin/env bash
# terraform plan을 실행하고, 출력에서 apiKey·signature 값을 가린 뒤에만 저장·표시한다.
# CloudStack provider는 요청이 실패하면 오류 메시지에 요청 URL(apiKey 평문 포함)을 출력하기 때문이다.
#
# 사용: tools/tf-plan-redacted.sh <작업 디렉터리> <plan 파일 이름> [출력 텍스트 경로] [-- plan 추가 인자...]
# 예:   tools/tf-plan-redacted.sh terraform/spike spike.tfplan /tmp/spike-plan.txt
#       tools/tf-plan-redacted.sh terraform/spike destroy.tfplan /tmp/destroy-plan.txt -- -destroy
#
# - 출력 텍스트는 저장소 밖(또는 .gitignore된 위치)에 둔다. 기본값은 $TMPDIR/<plan 이름>.txt
# - plan이 실패하면 plan 파일을 지운다 (plan 파일에는 변수 값이 평문으로 들어갈 수 있다)
# - 끝에 요약(리소스별 동작, Plan 줄)과 출력 내 apiKey/signature 문자열 개수를 표시한다
set -uo pipefail

dir="${1:?작업 디렉터리}"
plan="${2:?plan 파일 이름}"
out="${3:-${TMPDIR:-/tmp}/${plan}.txt}"
shift $(( $# >= 3 ? 3 : $# ))
[ "${1:-}" = "--" ] && shift

case "$(cd "$(dirname "$out")" && pwd)/" in
  "$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null)/"*)
    if ! git -C "$dir" check-ignore -q "$out"; then
      echo "출력 경로가 저장소 안이고 .gitignore 대상이 아니다: $out" >&2
      exit 2
    fi ;;
esac

redact() { sed -E 's/([?&](apiKey|apikey|signature)=)[^&" ]+/\1<REDACTED>/g'; }

(cd "$dir" && terraform plan -input=false -no-color -out="$plan" "$@") 2>&1 | redact > "$out"
rc=${PIPESTATUS[0]}
echo "plan exit=$rc, 출력: $out"
if [ "$rc" -ne 0 ]; then
  rm -f "$dir/$plan"
  echo "plan 실패: $dir/$plan 삭제"
  grep -E '^(Error|│ Error)' "$out" | head -10
  exit "$rc"
fi
echo "apiKey/signature 문자열: $(grep -ciE 'apikey|signature' "$out")개"
grep -E '^\s+# \S+ (will be|must be)|^Plan:|^No changes' "$out"
