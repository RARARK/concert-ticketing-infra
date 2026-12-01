"""Stage1 spike 앱.

/seats 는 실제 예매 기능이 아니라 합성 부하 측정용 API다 (메모리 데이터, Redis·DB 없음).
"""

import os
import socket

from fastapi import FastAPI

APP_VERSION = os.environ.get("APP_VERSION", "dev")
NODE = socket.gethostname()

ZONES = ("A", "B", "C", "D")
SEATS_PER_ZONE = 250


def _status(n: int) -> str:
    # 결정적 패턴: 응답 크기와 내용을 매 요청 동일하게 유지한다.
    if n % 7 == 0:
        return "sold"
    if n % 11 == 0:
        return "held"
    return "available"


SEATS = [
    {"id": f"{z}-{i:03d}", "zone": z, "status": _status(zi * SEATS_PER_ZONE + i)}
    for zi, z in enumerate(ZONES)
    for i in range(1, SEATS_PER_ZONE + 1)
]

app = FastAPI(title="spike-web", version=APP_VERSION)


@app.get("/healthz")
def healthz() -> dict:
    # 외부 의존 없음
    return {"status": "ok"}


@app.get("/")
def root() -> dict:
    return {"node": NODE, "version": APP_VERSION}


@app.get("/seats")
def seats() -> dict:
    return {"node": NODE, "version": APP_VERSION, "count": len(SEATS), "seats": SEATS}
