"""대기열 통합 테스트 (로컬 Compose, 5단계 지시서 3-3·6-1). 실행 중인 앱에 HTTP로 요청한다.

앱 설정별로 켠다 (실행 전 tests/app/reset_local.sh 로 예매·Redis를 비운다):
- EXPECT_QUEUE=1          → 앱: QUEUE_ENABLED=true QUEUE_CAPACITY=2 (입장 확인·확정 시 퇴장)
- EXPECT_QUEUE_SOLDOUT=1  → 앱: QUEUE_ENABLED=true QUEUE_CAPACITY=1000 QUEUE_RATE_PER_SEC=1000 (전 좌석 예매 → soldout)
"""

from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apiclient import call, new_user  # noqa: E402

BASE = os.environ.get("BASE_URL", "")
pytestmark = pytest.mark.skipif(not BASE, reason="BASE_URL 없음 (로컬 Compose 통합 테스트)")


def enter(user):
    return call(BASE, "POST", "/api/queue/1/enter", user)


def status(user):
    return call(BASE, "GET", "/api/queue/1/status", user)


def seats(user):
    return call(BASE, "GET", "/api/concerts/1/seats", user)


def hold(user, seat):
    return call(BASE, "POST", "/api/holds", user, {"concert_id": 1, "seat_id": seat})


def pay(user, hold_id):
    return call(BASE, "POST", "/api/payments", user, {"hold_id": hold_id})


@pytest.mark.skipif(not os.environ.get("EXPECT_QUEUE"), reason="EXPECT_QUEUE=1 (앱 QUEUE_CAPACITY=2)")
def test_queue_gate_fifo_and_leave_on_booking():
    flags = call(BASE, "GET", "/api/version").json()["flags"]
    assert flags["queue_enabled"] is True and flags["queue_capacity"] == 2

    a, b, c = new_user(), new_user(), new_user()
    ra, rb, rc = enter(a).json(), enter(b).json(), enter(c).json()
    assert [ra["state"], rb["state"], rc["state"]] == ["admitted", "admitted", "waiting"]
    assert ra["join_seq"] < rb["join_seq"] < rc["join_seq"]
    assert rc["position"] == 1 and rc["poll_seconds"] == 5
    assert enter(c).json()["join_seq"] == rc["join_seq"]  # 다시 줄 서도 순번 그대로

    # 미입장: 좌석 조회·선점 403 not_admitted (결정 2)
    for r in (seats(c), hold(c, 1)):
        assert r.status == 403 and r.json()["reason"] == "not_admitted"
    assert seats(new_user()).status == 403

    # 입장한 사용자: 좌석 → 선점 → 결제
    st = seats(a)
    assert st.status == 200
    seat = st.json()["seats"].index("A") + 1
    h = hold(a, seat)
    assert h.status == 201, h.body
    p = pay(a, h.json()["hold_id"])
    assert p.status == 201, p.body

    # 확정 → a 퇴장(배경 작업) → 다음 상태 확인에서 c 입장
    deadline = time.time() + 3
    while True:
        sc = status(c).json()
        if sc["state"] == "admitted" or time.time() > deadline:
            break
        time.sleep(0.1)
    assert sc["state"] == "admitted" and sc["admitted_at_ms"] > 0
    assert seats(c).status == 200
    assert status(a).status == 404  # 퇴장 → 줄에 없음

    m = call(BASE, "GET", "/metrics").body.decode()
    assert "ticketing_queue_admitted_total" in m and 'ticketing_queue_not_admitted_total{route="seats"}' in m


@pytest.mark.skipif(not os.environ.get("EXPECT_QUEUE_SOLDOUT"), reason="EXPECT_QUEUE_SOLDOUT=1 (앱 상한·속도 1000)")
def test_soldout_after_all_seats_booked():
    total = len(call(BASE, "GET", "/api/concerts/1/layout").json()["seats"])
    waiting = []

    def buy(seat):
        u = new_user()
        assert enter(u).json()["state"] == "admitted"
        h = hold(u, seat)
        assert h.status == 201, h.body
        assert pay(u, h.json()["hold_id"]).status == 201

    with ThreadPoolExecutor(32) as ex:
        list(ex.map(buy, range(1, total + 1)))

    # 매진 판단은 결제 응답 뒤 배경 작업 → 잠시 기다린다
    deadline = time.time() + 3
    while True:
        r = enter(new_user()).json()
        if r["state"] == "soldout" or time.time() > deadline:
            break
        time.sleep(0.2)
    assert r["state"] == "soldout"
    waiting.append(r)
    assert seats(new_user()).status == 403  # 줄에 없는 사람은 여전히 좌석 조회 불가
