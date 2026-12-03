"""브라우저 전체 흐름 확인 + 화면 캡처 (Playwright, 로컬 Compose 전용).

메인 → 좌석 배치도 → 선점 → 결제 → 확정 → 예매 내역. 다른 사용자의 선점·예매는 API로 미리 만들어 색을 확인한다.
추가로 확인: 폴링이 304로 오는지, 상태가 그대로일 때 좌석 DOM 변경이 0인지, 좌석 1개가 바뀌면 그 좌석만 바뀌는지.

실행 (Compose 네트워크 안):
  docker run --rm --network concert-ticketing-infra_default -v <repo>:/repo -w /repo \
    mcr.microsoft.com/playwright/python:v1.65.3-noble \
    sh -c "pip install -q playwright==1.65.3 && python tests/app/e2e/capture.py"
"""

import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apiclient import call, free_seats, new_user  # noqa: E402

FRONT = os.environ.get("FRONT_URL", "http://frontend:5173")
API = os.environ.get("API_URL", "http://app:8000")
OUT = Path(os.environ.get("OUT_DIR", "evidence/stage3"))
OUT.mkdir(parents=True, exist_ok=True)
report = {}


def other_users_activity():
    """다른 사용자: B구역에 선점 3석, 예매 3석 (화면 색 확인용)."""
    seats = [s for s in free_seats(API) if 251 <= s <= 500][:6]
    for i, seat in enumerate(seats):
        u = new_user()
        h = call(API, "POST", "/api/holds", u, {"concert_id": 1, "seat_id": seat}).json()
        if i % 2 == 0:
            call(API, "POST", "/api/payments", u, {"hold_id": h["hold_id"]})


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 1000}, locale="ko-KR")
    seats_status = []
    page.on("response", lambda r: seats_status.append(r.status) if "/seats" in r.url else None)
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    other_users_activity()

    page.goto(FRONT + "/")
    page.get_by_text("좌석 선택").wait_for()
    page.screenshot(path=OUT / "01-main.png")

    page.get_by_text("좌석 선택").click()
    page.locator("button.seat").first.wait_for()
    page.wait_for_timeout(1700)
    report["seat_buttons"] = page.locator("button.seat").count()
    page.screenshot(path=OUT / "02-seatmap.png", full_page=True)

    # 상태가 그대로일 때 좌석 DOM 변경 수 (2회 이상 폴링)
    page.evaluate(
        """() => { window.__mut = 0; new MutationObserver(m => { window.__mut += m.length })
           .observe(document.querySelector('.zones'), {subtree: true, attributes: true, childList: true}); }"""
    )
    seats_status.clear()
    page.wait_for_timeout(3500)
    report["unchanged_polls_status"] = seats_status[:]
    report["unchanged_dom_mutations"] = page.evaluate("window.__mut")

    # 다른 사용자가 좌석 1개를 선점 → 다음 폴링에서 그 좌석만 바뀌어야 함
    target = free_seats(API)[0]
    call(API, "POST", "/api/holds", new_user(), {"concert_id": 1, "seat_id": target})
    page.evaluate("window.__mut = 0")
    page.wait_for_timeout(2000)
    report["one_seat_changed_dom_mutations"] = page.evaluate("window.__mut")
    report["changed_seat_class"] = page.locator("button.seat").nth(target - 1).get_attribute("class")

    # 내 선점: A구역의 빈 좌석 하나 클릭 → 결제 화면
    mine = next(s for s in free_seats(API) if s <= 250)
    page.locator("button.seat").nth(mine - 1).click()
    page.wait_for_url("**/checkout/**")
    page.get_by_text("남은 시간").wait_for()
    page.screenshot(path=OUT / "03-checkout.png")

    page.get_by_text("결제하기").click()
    page.get_by_text("예매가 확정되었습니다").wait_for(timeout=10000)
    page.screenshot(path=OUT / "04-confirmed.png")

    page.get_by_text("예매 내역 보기").click()
    page.locator("table.bookings tbody tr").first.wait_for()
    report["my_bookings_rows"] = page.locator("table.bookings tbody tr").count()
    page.screenshot(path=OUT / "05-bookings.png")

    # 배치도로 돌아가 방금 예매한 좌석이 예매 완료로 보이는지
    page.goto(FRONT + "/concerts/1")
    page.locator("button.seat").first.wait_for()
    page.wait_for_timeout(1700)
    report["my_seat_class_after"] = page.locator("button.seat").nth(mine - 1).get_attribute("class")
    report["console_errors"] = errors
    browser.close()

print(json.dumps(report, ensure_ascii=False, indent=1))
