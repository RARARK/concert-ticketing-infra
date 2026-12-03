"""PostgreSQL 접근 (지시서 3-2). 모든 쿼리는 파라미터 바인딩(text + bindparams)으로 쓴다.

스키마·시드는 앱 시작 시 한 번. web 여러 대 × worker 여러 개가 동시에 시작하므로
트랜잭션 단위 advisory lock(`pg_advisory_xact_lock`)으로 한 번에 하나만 실행한다.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from .config import COMMAND_TIMEOUT_SECONDS, CONNECT_TIMEOUT_SECONDS, Settings
from .seats import seed_layout

log = logging.getLogger("ticketing.db")

KST = timezone(timedelta(hours=9))

# 스키마 초기화 직렬화용 advisory lock 키 (임의의 고정 정수)
SCHEMA_LOCK_KEY = 7_274_001

SEED_CONCERT = {
    "id": 1,
    "title": "Winter Open Live 2026",
    "venue": "Solid Arena",
    # 한국 시간 19:00 (UTC로 넣으면 화면에서 다음 날 새벽 4시가 됨 — 3단계 5번에서 발견해 수정)
    "starts_at": datetime(2026, 12, 24, 19, 0, tzinfo=KST),
    "price": 99000,
}

SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS concerts (
        id        integer PRIMARY KEY,
        title     text        NOT NULL,
        venue     text        NOT NULL,
        starts_at timestamptz NOT NULL,
        price     integer     NOT NULL CHECK (price >= 0)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS seats (
        id         integer PRIMARY KEY,
        concert_id integer NOT NULL REFERENCES concerts (id),
        zone       text    NOT NULL,
        row_no     integer NOT NULL,
        seat_no    integer NOT NULL,
        UNIQUE (concert_id, zone, row_no, seat_no)
    )
    """,
    # UNIQUE (concert_id, seat_id)는 어떤 모드에서도 끄지 않는다 (중복 예매 최종 방어선)
    # hold_id UNIQUE: 같은 hold_id로 다시 결제하면 기존 예매를 돌려준다 (1-1절 D12)
    """
    CREATE TABLE IF NOT EXISTS bookings (
        id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        concert_id integer     NOT NULL REFERENCES concerts (id),
        seat_id    integer     NOT NULL REFERENCES seats (id),
        user_id    uuid        NOT NULL,
        hold_id    uuid        NOT NULL UNIQUE,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (concert_id, seat_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS bookings_user_idx ON bookings (user_id)",
)


def create_engine(settings: Settings) -> AsyncEngine:
    # 최솟값 = 최댓값 (max_overflow=0, 4주차). 풀 대기도 1초로 짧게: 커넥션이 모자라면 503으로 드러나게 한다
    return create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=0,
        pool_timeout=CONNECT_TIMEOUT_SECONDS,
        pool_recycle=1800,
        connect_args={
            "timeout": CONNECT_TIMEOUT_SECONDS,
            "command_timeout": COMMAND_TIMEOUT_SECONDS,
            "server_settings": {"application_name": "ticketing-app"},
        },
    )


async def init_schema(engine: AsyncEngine) -> bool:
    """스키마·시드. 이번 호출에서 시드를 넣었으면 True."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEMA_LOCK_KEY})
        for stmt in SCHEMA_SQL:
            await conn.execute(text(stmt))

        exists = await conn.scalar(text("SELECT 1 FROM concerts WHERE id = :id"), {"id": SEED_CONCERT["id"]})
        if exists:
            return False
        await conn.execute(
            text(
                "INSERT INTO concerts (id, title, venue, starts_at, price) "
                "VALUES (:id, :title, :venue, :starts_at, :price)"
            ),
            SEED_CONCERT,
        )
        await conn.execute(
            text("INSERT INTO seats (id, concert_id, zone, row_no, seat_no) VALUES (:id, :cid, :zone, :row, :no)"),
            [
                {"id": sid, "cid": SEED_CONCERT["id"], "zone": z, "row": r, "no": n}
                for sid, z, r, n in seed_layout()
            ],
        )
        return True


async def list_concerts(engine: AsyncEngine) -> list[dict]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT id, title, venue, starts_at, price FROM concerts ORDER BY id"))
        return [
            {"id": r.id, "title": r.title, "venue": r.venue, "starts_at": r.starts_at.isoformat(), "price": r.price}
            for r in rows
        ]


async def load_layout(engine: AsyncEngine, concert_id: int) -> list[tuple[int, str, int, int]] | None:
    """좌석 배치 (id 순). 공연이 없으면 None."""
    async with engine.connect() as conn:
        exists = await conn.scalar(text("SELECT 1 FROM concerts WHERE id = :id"), {"id": concert_id})
        if not exists:
            return None
        rows = await conn.execute(
            text("SELECT id, zone, row_no, seat_no FROM seats WHERE concert_id = :cid ORDER BY id"),
            {"cid": concert_id},
        )
        return [(r.id, r.zone, r.row_no, r.seat_no) for r in rows]


async def sold_seat_ids(engine: AsyncEngine, concert_id: int) -> set[int]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT seat_id FROM bookings WHERE concert_id = :cid"), {"cid": concert_id})
        return {r.seat_id for r in rows}


async def booking_count(engine: AsyncEngine, concert_id: int) -> int:
    """확정 예매 수 (대기열 매진 판단, 결제 응답 뒤 배경 작업에서만 호출)."""
    async with engine.connect() as conn:
        r = await conn.execute(text("SELECT count(*) FROM bookings WHERE concert_id = :cid"), {"cid": concert_id})
        return int(r.scalar_one())


async def is_sold(engine: AsyncEngine, concert_id: int, seat_id: int) -> bool:
    async with engine.connect() as conn:
        v = await conn.scalar(
            text("SELECT 1 FROM bookings WHERE concert_id = :cid AND seat_id = :sid"),
            {"cid": concert_id, "sid": seat_id},
        )
        return v is not None


async def booking_by_hold(engine: AsyncEngine, hold_id: str) -> tuple[int, str] | None:
    """(booking_id, user_id) 또는 None (D12: 같은 hold_id 재결제 확인)."""
    async with engine.connect() as conn:
        row = (
            await conn.execute(text("SELECT id, user_id FROM bookings WHERE hold_id = :hid"), {"hid": hold_id})
        ).first()
        return (row.id, str(row.user_id)) if row else None


async def insert_booking(engine: AsyncEngine, concert_id: int, seat_id: int, user_id: str, hold_id: str) -> int:
    """예매 확정. 유니크 위반이면 sqlalchemy IntegrityError가 그대로 올라간다 (호출한 쪽이 판단)."""
    async with engine.begin() as conn:
        return await conn.scalar(
            text(
                "INSERT INTO bookings (concert_id, seat_id, user_id, hold_id) "
                "VALUES (:cid, :sid, :uid, :hid) RETURNING id"
            ),
            {"cid": concert_id, "sid": seat_id, "uid": user_id, "hid": hold_id},
        )


async def list_bookings(engine: AsyncEngine, user_id: str) -> list[dict]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT b.id, b.concert_id, c.title, c.venue, c.starts_at, b.seat_id, s.zone, s.row_no, s.seat_no, "
                "b.created_at FROM bookings b "
                "JOIN seats s ON s.id = b.seat_id JOIN concerts c ON c.id = b.concert_id "
                "WHERE b.user_id = :uid ORDER BY b.created_at DESC, b.id DESC"
            ),
            {"uid": user_id},
        )
        return [
            {
                "booking_id": r.id,
                "concert_id": r.concert_id,
                "title": r.title,
                "venue": r.venue,
                "starts_at": r.starts_at.isoformat(),
                "seat_id": r.seat_id,
                "zone": r.zone,
                "row": r.row_no,
                "no": r.seat_no,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
