"""Redis·DB 없이 확인할 수 있는 API 동작. 의존성 주소는 닫힌 포트(127.0.0.1:1)라 연결이 바로 거부된다."""

import pytest
from fastapi.testclient import TestClient

from ticketing.config import load_settings
from ticketing.main import create_app
from ticketing.worker import Worker


@pytest.fixture()
def client():
    settings = load_settings(
        {
            "APP_VERSION": "0.1.0-test",
            "DATABASE_URL": "postgresql://u:p@127.0.0.1:1/d",
            "REDIS_URL": "redis://127.0.0.1:1/0",
            "REQUEST_LOG": "false",
        }
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_healthz_without_dependencies(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/", "/api/version"])
def test_version(client, path):
    r = client.get(path)
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "0.1.0-test"
    assert body["node"]


@pytest.mark.parametrize("path", ["/api/concerts", "/api/concerts/1/layout", "/api/concerts/1/seats"])
def test_db_down_returns_503(client, path):
    r = client.get(path)
    assert r.status_code == 503
    assert r.json() == {"detail": "dependency unavailable", "dependency": "db"}


USER = {"X-User-Id": "3f1c2b9e-7a64-4f0e-9d2a-0a1b2c3d4e5f"}


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("post", "/api/holds", {"concert_id": 1, "seat_id": 1}),
        ("post", "/api/payments", {"hold_id": "3f1c2b9e-7a64-4f0e-9d2a-0a1b2c3d4e5f"}),
        ("get", "/api/bookings", None),
        ("delete", "/api/holds/3f1c2b9e-7a64-4f0e-9d2a-0a1b2c3d4e5f", None),
    ],
)
@pytest.mark.parametrize("headers", [{}, {"X-User-Id": "not-a-uuid"}])
def test_user_id_required(client, method, path, body, headers):
    kwargs = {"headers": headers}
    if body is not None:
        kwargs["json"] = body
    r = getattr(client, method)(path, **kwargs)
    assert r.status_code == 400


def test_hold_validation(client):
    r = client.post("/api/holds", json={"concert_id": 1, "seat_id": 0}, headers=USER)
    assert r.status_code == 422


@pytest.mark.parametrize(
    "method,path,body,dep",
    [
        ("post", "/api/holds", {"concert_id": 1, "seat_id": 1}, "db"),
        ("post", "/api/payments", {"hold_id": "3f1c2b9e-7a64-4f0e-9d2a-0a1b2c3d4e5f"}, "db"),
        ("get", "/api/bookings", None, "db"),
        ("delete", "/api/holds/3f1c2b9e-7a64-4f0e-9d2a-0a1b2c3d4e5f", None, "redis"),
    ],
)
def test_write_apis_503_when_dependency_down(client, method, path, body, dep):
    kwargs = {"headers": USER}
    if body is not None:
        kwargs["json"] = body
    r = getattr(client, method)(path, **kwargs)
    assert r.status_code == 503
    assert r.json()["dependency"] == dep


def test_version_flags(client):
    assert client.get("/api/version").json()["flags"] == {
        "lock_mode": "redis",
        "cache_enabled": True,
        "queue_enabled": False,
        "queue_capacity": 200,
        "queue_rate_per_sec": 10,
        "queue_session_seconds": 600,
        "queue_poll_seconds": 5,
        "hold_ttl_seconds": 300,
    }


def test_metrics(client):
    client.get("/healthz")
    client.get("/api/concerts")
    r = client.get("/metrics")
    assert r.status_code == 200
    text = r.text
    assert 'ticketing_http_requests_total{method="GET",route="/healthz",status="200"}' in text
    assert 'ticketing_dependency_errors_total{dependency="db"}' in text


def test_worker_disables_proxy_headers():
    # D4: uvicorn의 X-Forwarded-For 자동 처리를 끈다
    assert Worker.CONFIG_KWARGS["proxy_headers"] is False
