"""통합 테스트 (로컬 Compose 위). 실행 중인 앱에 HTTP로 요청한다.

BASE_URL이 없으면 건너뛴다. 앱 설정에 따라 일부 테스트만 켜진다 (앱의 /api/version flags와 아래 환경변수):
- 기본(HOLD_TTL 300, PAYMENT_DELAY 300, FAIL 0): 흐름·충돌·취소·재시도 안전·예매 좌석 선점 거절
- EXPECT_HOLD_TTL=5      → 선점 만료 테스트 (앱도 HOLD_TTL_SECONDS=5로 띄움)
- EXPECT_PAYMENT_FAIL=1  → 402 테스트 (앱 PAYMENT_FAIL_RATE=1)
- EXPECT_DEADLINE=1      → 결제 기한 503 테스트 (앱 PAYMENT_DELAY_MS=3000)
"""

from __future__ import annotations

import os
import random
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apiclient import call, free_seats, new_user, seat_status  # noqa: E402

BASE = os.environ.get("BASE_URL", "")
pytestmark = pytest.mark.skipif(not BASE, reason="BASE_URL 없음 (로컬 Compose 통합 테스트)")
# 대기열 켬(EXPECT_QUEUE*)이면 좌석 조회·선점에 입장이 필요해 기본 테스트는 건너뛴다 (test_queue_flow.py)
DEFAULT_MODE = not any(
    os.environ.get(k)
    for k in ("EXPECT_HOLD_TTL", "EXPECT_PAYMENT_FAIL", "EXPECT_DEADLINE", "EXPECT_QUEUE", "EXPECT_QUEUE_SOLDOUT")
)
default_only = pytest.mark.skipif(not DEFAULT_MODE, reason="기본 설정 전용")


POLL_BOUND = 1.5  # 프론트 폴링 주기 (지시서 4절)


def measure(name: str, seconds: float) -> None:
    # pytest -s 로 실행하면 반영 시간이 출력된다 (결과 문서 기록용)
    print(f"MEASURE {name} {seconds * 1000:.0f}ms")


def wait_state(seat: int, want: str, bound: float = POLL_BOUND, step: float = 0.05) -> float:
    """좌석 상태가 want가 될 때까지 걸린 시간. bound를 넘기면 실패."""
    t0 = time.perf_counter()
    while True:
        if seat_status(BASE)[seat - 1] == want:
            return time.perf_counter() - t0
        if time.perf_counter() - t0 > bound:
            raise AssertionError(f"seat {seat}: {want} not visible within {bound}s")
        time.sleep(step)


def pick_seat() -> int:
    return random.choice(free_seats(BASE))


def hold(user: str, seat: int):
    return call(BASE, "POST", "/api/holds", user, {"concert_id": 1, "seat_id": seat})


def pay(user: str, hold_id: str):
    return call(BASE, "POST", "/api/payments", user, {"hold_id": hold_id})


@default_only
def test_full_flow_list_hold_pay_bookings():
    user = new_user()
    concerts = call(BASE, "GET", "/api/concerts").json()
    assert concerts and concerts[0]["id"] == 1

    seat = pick_seat()
    r = hold(user, seat)
    assert r.status == 201, r.body
    h = r.json()
    assert h["seat_id"] == seat and h["expires_at"]
    assert seat_status(BASE)[seat - 1] == "H"

    p = pay(user, h["hold_id"])
    assert p.status == 201, p.body
    booking_id = p.json()["booking_id"]
    assert seat_status(BASE)[seat - 1] == "S"

    mine = call(BASE, "GET", "/api/bookings", user).json()
    assert [b["booking_id"] for b in mine] == [booking_id]
    assert mine[0]["seat_id"] == seat and mine[0]["zone"] in "ABCD"
    # 다른 사용자의 내역에는 보이지 않는다
    assert call(BASE, "GET", "/api/bookings", new_user()).json() == []


@default_only
def test_payment_retry_with_same_hold_returns_existing_booking():
    # D12: 응답을 못 받은 뒤 같은 hold_id로 다시 보내도 안전
    user = new_user()
    h = hold(user, pick_seat()).json()
    first = pay(user, h["hold_id"])
    assert first.status == 201
    again = pay(user, h["hold_id"])
    assert again.status == 200
    assert again.json() == {"booking_id": first.json()["booking_id"], "already_booked": True}
    assert len(call(BASE, "GET", "/api/bookings", user).json()) == 1
    # 남의 hold_id로는 기존 예매를 볼 수 없다
    assert pay(new_user(), h["hold_id"]).status == 404


@default_only
def test_second_hold_conflicts():
    seat = pick_seat()
    assert hold(new_user(), seat).status == 201
    r = hold(new_user(), seat)
    assert r.status == 409 and r.json()["reason"] == "held"


@default_only
def test_hold_on_sold_seat_conflicts():
    user = new_user()
    seat = pick_seat()
    h = hold(user, seat).json()
    assert pay(user, h["hold_id"]).status == 201
    r = hold(new_user(), seat)
    assert r.status == 409 and r.json()["reason"] == "sold"


@default_only
def test_cancel_hold_only_by_owner():
    user = new_user()
    seat = pick_seat()
    h = hold(user, seat).json()
    assert call(BASE, "DELETE", f"/api/holds/{h['hold_id']}", new_user()).status == 404
    assert call(BASE, "DELETE", f"/api/holds/{h['hold_id']}", user).status == 204
    assert seat_status(BASE)[seat - 1] == "A"
    assert call(BASE, "DELETE", f"/api/holds/{h['hold_id']}", user).status == 404
    # 취소한 hold로는 결제할 수 없다
    r = pay(user, h["hold_id"])
    assert r.status == 409 and r.json()["reason"] == "hold_expired"


@default_only
def test_pay_with_other_users_hold_is_404():
    h = hold(new_user(), pick_seat()).json()
    assert pay(new_user(), h["hold_id"]).status == 404


@default_only
def test_unknown_seat_and_concert():
    assert hold(new_user(), 5000).status == 404
    assert call(BASE, "POST", "/api/holds", new_user(), {"concert_id": 9, "seat_id": 1}).status == 404


@default_only
def test_state_reflected_within_poll_interval():
    """선점·확정·취소가 다음 폴링(1.5초) 안에 보인다 (캐시 켬: 무효화, 끔: 매번 계산)."""
    user = new_user()
    seat = pick_seat()
    h = hold(user, seat).json()
    measure("hold->H", wait_state(seat, "H"))
    assert pay(user, h["hold_id"]).status == 201
    measure("pay->S", wait_state(seat, "S"))

    seat2 = pick_seat()
    h2 = hold(user, seat2).json()
    wait_state(seat2, "H")
    assert call(BASE, "DELETE", f"/api/holds/{h2['hold_id']}", user).status == 204
    measure("cancel->A", wait_state(seat2, "A"))


@default_only
def test_seats_304_and_etag_changes():
    path = "/api/concerts/1/seats"
    first = call(BASE, "GET", path)
    etag = first.headers["ETag"]
    assert first.status == 200 and first.json()["version"] == etag.strip('"')
    same = call(BASE, "GET", path, headers={"If-None-Match": etag})
    assert same.status == 304 and same.body == b""
    print(f"MEASURE seats_200_bytes {len(first.body)}")

    seat = pick_seat()
    assert hold(new_user(), seat).status == 201
    wait_state(seat, "H")
    changed = call(BASE, "GET", path, headers={"If-None-Match": etag})
    assert changed.status == 200 and changed.headers["ETag"] != etag


@pytest.mark.skipif(not os.environ.get("EXPECT_HOLD_TTL"), reason="EXPECT_HOLD_TTL 없음")
def test_hold_expires_then_payment_409():
    ttl = int(os.environ["EXPECT_HOLD_TTL"])
    user = new_user()
    seat = pick_seat()
    h = hold(user, seat).json()
    assert seat_status(BASE)[seat - 1] == "H"
    # TTL 만료에는 무효화 신호가 없다 → 만료 시각부터 빈 좌석이 보일 때까지 (캐시 켬이면 스냅샷 TTL 1초가 상한)
    time.sleep(ttl - 0.2)
    measure("ttl_expiry->A(after ttl-0.2s)", wait_state(seat, "A", bound=POLL_BOUND + 0.2))
    r = pay(user, h["hold_id"])
    assert r.status == 409 and r.json()["reason"] == "hold_expired"


@pytest.mark.skipif(not os.environ.get("EXPECT_PAYMENT_FAIL"), reason="EXPECT_PAYMENT_FAIL 없음")
def test_payment_failure_keeps_hold():
    user = new_user()
    seat = pick_seat()
    h = hold(user, seat).json()
    r = pay(user, h["hold_id"])
    assert r.status == 402
    # hold는 유지 → 좌석은 여전히 선점, 다른 사람은 못 잡음
    assert seat_status(BASE)[seat - 1] == "H"
    assert hold(new_user(), seat).status == 409


@pytest.mark.skipif(not os.environ.get("EXPECT_DEADLINE"), reason="EXPECT_DEADLINE 없음")
def test_payment_deadline_503_and_no_booking():
    user = new_user()
    h = hold(user, pick_seat()).json()
    t0 = time.perf_counter()
    r = pay(user, h["hold_id"])
    elapsed = time.perf_counter() - t0
    assert r.status == 503 and r.json()["dependency"] == "deadline"
    assert elapsed < 3.0  # HAProxy timeout server 3초보다 먼저 (D11)
    assert call(BASE, "GET", "/api/bookings", user).json() == []
