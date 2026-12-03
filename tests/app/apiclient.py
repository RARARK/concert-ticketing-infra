"""표준 라이브러리만 쓰는 API 클라이언트 (통합 테스트·경합 스크립트 공용).

loadgen VM 등 추가 설치 없이 쓰기 위해 urllib만 사용한다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid


class Resp:
    def __init__(self, status: int, headers, body: bytes):
        self.status = status
        self.headers = headers
        self.body = body

    def json(self):
        return json.loads(self.body) if self.body else None


def new_user() -> str:
    return str(uuid.uuid4())


def call(base: str, method: str, path: str, user: str | None = None, body=None, headers=None, timeout=10.0) -> Resp:
    h = {"Accept": "application/json"}
    if user:
        h["X-User-Id"] = user
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return Resp(r.status, r.headers, r.read())
    except urllib.error.HTTPError as e:
        return Resp(e.code, e.headers, e.read())


def seat_status(base: str, concert_id: int = 1) -> str:
    return call(base, "GET", f"/api/concerts/{concert_id}/seats").json()["seats"]


def free_seats(base: str, concert_id: int = 1) -> list[int]:
    """빈 좌석 id 목록 (layout 순서 = 좌석 id 순)."""
    layout = call(base, "GET", f"/api/concerts/{concert_id}/layout").json()["seats"]
    status = seat_status(base, concert_id)
    return [row[0] for row, st in zip(layout, status) if st == "A"]
