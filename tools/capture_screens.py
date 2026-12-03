"""VM 배포(LB 경유)에서 결제 실패·선점 만료 화면을 캡처한다 (evidence/stage3/06·07, 2026-12-03).

직접 실행하지 않고 tools/capture-screens.sh로 Playwright 컨테이너 안에서 실행한다.
  MODE=failed   빈 좌석 하나 선점 → 결제하기 → "결제에 실패했습니다" 화면 저장 → 선점 취소(좌석 반환).
                앱에 PAYMENT_FAIL_RATE=1이 켜져 있어야 한다 (deploy-web.sh flags, 끝나면 0으로 되돌린다)
  MODE=expired  빈 좌석 하나 선점 → HOLD_TTL_SECONDS가 지나 "선점 시간이 끝났습니다" 화면 저장 (최대 6분 대기)
화면 아래 node 값(VM 호스트 이름, 학번 포함)은 저장 직전에 web-N으로 바꾸고, 학번 형식이 남으면 저장하지 않는다.
결과는 OUT_DIR에 저장된다. 이미지를 눈으로 확인한 뒤 evidence/로 옮긴다.
"""
import os, re, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

FRONT = os.environ["FRONT_URL"].rstrip("/")
MODE = os.environ["MODE"]
OUT = Path(os.environ.get("OUT_DIR", "/out"))
OUT.mkdir(parents=True, exist_ok=True)

MASK_JS = r"""() => {
  let n = 0;
  for (const el of document.querySelectorAll('footer.version span')) {
    const t = el.textContent;
    const m = t.replace(/node\s+\S*?(web-\d+)\b/, 'node $1');
    if (m !== t) { el.textContent = m; n++; }
    if (/\d{6,}/.test(el.textContent)) { el.textContent = el.textContent.replace(/\d{6,}/g, '<가림>'); n++; }
  }
  return n;
}"""

def shot(page, name):
    page.wait_for_timeout(500)
    masked = page.evaluate(MASK_JS)
    leftover = page.evaluate("() => document.body.innerText")
    if re.search(r"ct-\d+|\d{8}", leftover):
        sys.exit("가림 실패: 화면에 학번 형식이 남음 — 저장 안 함")
    page.screenshot(path=OUT / name)
    print(f"저장 {name} (가림 {masked}곳)")

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1280, "height": 900})
    page.goto(FRONT + "/concerts/1")
    page.locator("button.seat").first.wait_for()
    page.wait_for_timeout(1700)
    free = page.locator('button.seat[aria-label$="빈 좌석"]')
    seat = free.nth(37)
    print("좌석:", seat.get_attribute("aria-label"))
    seat.click()
    page.wait_for_url("**/checkout/**")
    page.get_by_text("남은 시간").wait_for()
    if MODE == "failed":
        page.get_by_text("결제하기").click()
        page.get_by_text("결제에 실패했습니다").wait_for(timeout=15000)
        shot(page, "06-payment-failed.png")
        page.locator("button.secondary").last.click()  # 선점 취소 (좌석 반환)
        page.wait_for_timeout(1500)
        print("선점 취소 후 URL:", page.url)
    elif MODE == "expired":
        t0 = time.time()
        page.get_by_text("선점 시간이 끝났습니다").wait_for(timeout=360000)
        print(f"만료 표시까지 {time.time()-t0:.0f}s")
        shot(page, "07-hold-expired.png")
    b.close()
