"""Spike 앱(terraform/spike/app/main.py) 단위 테스트.

실행: pip install -r terraform/spike/app/requirements-test.txt && pytest tests/spike
"""

import importlib
import sys
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

APP_DIR = Path(__file__).resolve().parents[2] / "terraform" / "spike" / "app"


@pytest.fixture()
def load_app(monkeypatch):
    """환경변수를 바꿔 가며 앱 모듈을 새로 불러온다."""
    monkeypatch.syspath_prepend(str(APP_DIR))

    def _load(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        sys.modules.pop("main", None)
        return importlib.import_module("main")

    yield _load
    sys.modules.pop("main", None)


def test_healthz_returns_ok_without_dependencies(load_app):
    client = TestClient(load_app().app)
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_root_shows_node_and_version(load_app):
    main = load_app(APP_VERSION="test-1.2.3")
    r = TestClient(main.app).get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "test-1.2.3"
    assert body["node"] == main.NODE and body["node"]


def test_version_defaults_to_dev(load_app, monkeypatch):
    monkeypatch.delenv("APP_VERSION", raising=False)
    assert TestClient(load_app().app).get("/").json()["version"] == "dev"


def test_seats_returns_1000_seats_in_4_zones(load_app):
    r = TestClient(load_app().app).get("/seats")
    assert r.status_code == 200
    body = r.json()
    seats = body["seats"]
    assert body["count"] == 1000 == len(seats)
    assert Counter(s["zone"] for s in seats) == {"A": 250, "B": 250, "C": 250, "D": 250}
    assert len({s["id"] for s in seats}) == 1000
    assert seats[0]["id"] == "A-001" and seats[-1]["id"] == "D-250"
    assert {s["status"] for s in seats} <= {"available", "held", "sold"}


def test_seats_response_is_deterministic(load_app):
    """부하 측정용이라 매 요청 응답 내용·크기가 같아야 한다."""
    client = TestClient(load_app().app)
    first, second = client.get("/seats"), client.get("/seats")
    assert first.content == second.content
    assert Counter(s["status"] for s in first.json()["seats"]) == {"available": 780, "sold": 142, "held": 78}
