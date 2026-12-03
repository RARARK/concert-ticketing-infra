"""대기열 API (5단계 지시서 3-3·3-4, 결정 2·8). Redis·DB 없이 확인할 수 있는 동작.

의존성 주소는 닫힌 포트(127.0.0.1:1)라 연결이 바로 거부된다. 배치(layout)는 프로세스 캐시에 미리 넣어
DB 없이도 대기열·입장 확인 단계까지 가게 한다 → Redis 오류가 503 dependency=redis로 나오는지(fail-closed) 본다.
"""

import pytest
from fastapi.testclient import TestClient

from ticketing.config import load_settings
from ticketing.main import create_app
from ticketing.seats import hold_key

USER = {"X-User-Id": "3f1c2b9e-7a64-4f0e-9d2a-0a1b2c3d4e5f"}


def make_client(queue: bool):
    settings = load_settings(
        {
            "APP_VERSION": "0.2.0-test",
            "DATABASE_URL": "postgresql://u:p@127.0.0.1:1/d",
            "REDIS_URL": "redis://127.0.0.1:1/0",
            "REQUEST_LOG": "false",
            "QUEUE_ENABLED": "true" if queue else "false",
            "QUEUE_SESSION_SECONDS": "90",
        }
    )
    app = create_app(settings)
    return app, TestClient(app)


def preload_layout(app, concert_id=1):
    app.state.ticketing["layout"][concert_id] = {
        "seat_ids": [1, 2],
        "seat_set": frozenset({1, 2}),
        "hold_keys": [hold_key(concert_id, 1), hold_key(concert_id, 2)],
        "body": b"{}",
    }


@pytest.fixture()
def queue_on():
    app, c = make_client(True)
    with c:
        preload_layout(app)
        yield c


@pytest.fixture()
def queue_off():
    app, c = make_client(False)
    with c:
        preload_layout(app)
        yield c


REDIS_DOWN = {"detail": "dependency unavailable", "dependency": "redis"}


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("post", "/api/queue/1/enter", None),
        ("get", "/api/queue/1/status", None),
        ("get", "/api/concerts/1/seats", None),  # 입장 확인
        ("post", "/api/holds", {"concert_id": 1, "seat_id": 1}),  # 입장 확인
    ],
)
def test_queue_fail_closed_when_redis_down(queue_on, method, path, body):
    r = queue_on.request(method.upper(), path, json=body, headers=USER)
    assert r.status_code == 503
    assert r.json() == REDIS_DOWN


def test_healthz_ok_when_redis_down(queue_on):
    assert queue_on.get("/healthz").status_code == 200


def test_seats_without_user_is_not_admitted(queue_on):
    # 사용자 ID가 없으면 Redis를 보지 않고 403
    r = queue_on.get("/api/concerts/1/seats")
    assert r.status_code == 403
    assert r.json()["reason"] == "not_admitted"


@pytest.mark.parametrize("path", ["/api/queue/1/status"])
def test_queue_requires_user(queue_on, path):
    assert queue_on.get(path).status_code == 400


def test_queue_checks_concert_before_queue(queue_on):
    queue_on.app.state.ticketing["layout"].clear()
    # 배치가 없으면 DB를 보러 감 → DB 오류 503 (공연 확인이 대기열보다 먼저)
    r = queue_on.post("/api/queue/1/enter", headers=USER)
    assert r.status_code == 503 and r.json()["dependency"] == "db"


def test_payment_not_gated_by_queue(queue_on):
    # 결제는 입장 확인을 하지 않는다 (결정 2): DB 조회 단계까지 가서 db 503
    r = queue_on.post("/api/payments", json={"hold_id": USER["X-User-Id"]}, headers=USER)
    assert r.status_code == 503 and r.json()["dependency"] == "db"


# --- 대기열 끔: 4단계와 같은 동작 (회귀 없음) ---


def test_queue_off_seats_unchanged(queue_off):
    # 입장 확인 없이(사용자 ID 없어도 403 아님) 바로 상태 조회 → 캐시(기본 켬)의 Redis 오류 503 (4단계와 같은 응답)
    r = queue_off.get("/api/concerts/1/seats")
    assert r.status_code == 503 and r.json()["dependency"] == "redis"


def test_queue_off_holds_unchanged(queue_off):
    r = queue_off.post("/api/holds", json={"concert_id": 1, "seat_id": 1}, headers=USER)
    assert r.status_code == 503 and r.json()["dependency"] == "db"


@pytest.mark.parametrize("method,path", [("post", "/api/queue/1/enter"), ("get", "/api/queue/1/status")])
def test_queue_off_endpoints_admit_without_redis(queue_off, method, path):
    r = queue_off.request(method.upper(), path, headers=USER)
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "admitted" and body["queue_enabled"] is False


def test_version_flags_include_queue_values(queue_on):
    flags = queue_on.get("/api/version").json()["flags"]
    assert flags == {
        "lock_mode": "redis",
        "cache_enabled": True,
        "queue_enabled": True,
        "queue_capacity": 200,
        "queue_rate_per_sec": 10,
        "queue_session_seconds": 90,
        "queue_poll_seconds": 5,
        "hold_ttl_seconds": 300,
    }


def test_queue_metrics_exported(queue_on):
    text = queue_on.get("/metrics").text
    for name in (
        "ticketing_queue_waiting",
        "ticketing_queue_active",
        "ticketing_queue_admitted_total",
        "ticketing_queue_wait_seconds",
        "ticketing_queue_not_admitted_total",
    ):
        assert name in text
