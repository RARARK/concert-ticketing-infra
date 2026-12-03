#!/usr/bin/env bash
# VM 배포(LB 경유) 화면 캡처: 결제 실패(402)·선점 만료. Windows Git Bash에서 실행 (Docker 필요).
#
# 사용: tools/capture-screens.sh failed|expired
#   failed  전에 tools/deploy-web.sh flags PAYMENT_FAIL_RATE=1, 끝나면 flags PAYMENT_FAIL_RATE=0 + check
#   결과: tools/results/capture/ (gitignore). 이미지를 확인한 뒤 evidence/로 복사한다
# 좌석 1개를 선점한다(failed는 캡처 후 취소, expired는 TTL로 만료). 예매는 만들지 않는다.
# LB 주소는 ct_load(terraform output)에서 읽고 파일에 쓰지 않는다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
mode="${1:-}"
case "$mode" in failed | expired) ;; *) echo "사용: $0 failed|expired" >&2; exit 2 ;; esac
ct_load
out="$here/results/capture"
mkdir -p "$out"
# 이미지·패키지 버전은 THIRD_PARTY.md의 Playwright 줄과 같게 고정
MSYS_NO_PATHCONV=1 docker run --rm \
  -e MODE="$mode" -e FRONT_URL="http://$CT_LB_IP" -e OUT_DIR=/out \
  -v "$(cygpath -w "$here/capture_screens.py"):/cap/capture_screens.py:ro" \
  -v "$(cygpath -w "$out"):/out" \
  mcr.microsoft.com/playwright/python:v1.65.3-noble \
  sh -c "pip install -q playwright==1.65.3 && python /cap/capture_screens.py" 2>&1 \
  | sed -E 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/<IP>/g'
echo "결과: $out"
