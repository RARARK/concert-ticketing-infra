"""콘서트 티켓팅 앱 (3단계 MVP). 지시서: docs/private/stage3-app-mvp-brief.md

- 2번: /healthz, /, /api/version, /metrics, 공연 목록, 좌석 배치, 좌석 상태(압축·ETag·304)
- 3번: 선점(LOCK_MODE), 선점 취소, 모의 결제·확정(D11 기한, D12 재시도 안전), 예매 내역
- 4번: 좌석 상태 캐시(CACHE_ENABLED=true: Redis 스냅샷 + 무효화, seatcache.py)
- 5단계: 대기열(QUEUE_ENABLED=true: queue.py, 지시서 docs/private/stage5-improve-brief.md 3절)
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import socket
import time
import uuid
from typing import Any

import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import db, metrics
from .clientip import resolve_client_ip
from .config import (
    COMMAND_TIMEOUT_SECONDS,
    CONNECT_TIMEOUT_SECONDS,
    PAYMENT_DEADLINE_SECONDS,
    Settings,
    load_settings,
)
from .holds import Hold, HoldStore
from .queue import QueueStatus, QueueStore
from .seatcache import SeatStatusCache
from .seats import ZONES, build_status, etag_matches, hold_key, status_etag

NODE = socket.gethostname()
log = logging.getLogger("ticketing")
reqlog = logging.getLogger("ticketing.request")


class DependencyUnavailable(Exception):
    def __init__(self, dependency: str):
        super().__init__(dependency)
        self.dependency = dependency


@contextlib.asynccontextmanager
async def dependency(name: str):
    """Redis·DB 오류를 503으로 바꾼다 (지시서 3-7). 오류 메시지는 로그에 종류만 남긴다."""
    try:
        yield
    except DependencyUnavailable:
        raise
    except (RedisError, SQLAlchemyError, OSError, TimeoutError) as e:
        log.warning("dependency_error dependency=%s error=%s", name, type(e).__name__)
        raise DependencyUnavailable(name) from None


def user_id_from(request: Request) -> str | None:
    """X-User-Id (프론트가 만든 UUID). 형식이 틀리면 None."""
    raw = request.headers.get("x-user-id")
    if not raw:
        return None
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        return None


def require_user(request: Request) -> str:
    """선점·결제·내역은 X-User-Id 필수 (지시서 3-3). 없거나 UUID가 아니면 400."""
    user = user_id_from(request)
    if user is None:
        raise HTTPException(status_code=400, detail="X-User-Id header (UUID) required")
    return user


class HoldRequest(BaseModel):
    concert_id: int = Field(gt=0)
    seat_id: int = Field(gt=0)


class PaymentRequest(BaseModel):
    hold_id: uuid.UUID


def conflict(detail: str, reason: str) -> JSONResponse:
    return JSONResponse({"detail": detail, "reason": reason}, status_code=409)


class RequestObserver:
    """요청 로그 + 지표 (지시서 3-6). BaseHTTPMiddleware보다 가벼운 순수 ASGI 미들웨어."""

    def __init__(self, app, get_settings):
        self.app = app
        self.get_settings = get_settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start = time.perf_counter()
        status_holder = {"status": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed = time.perf_counter() - start
            route = getattr(scope.get("route"), "path", "other")
            method = scope["method"]
            status = status_holder["status"]
            metrics.REQUESTS.labels(method, route, str(status)).inc()
            metrics.LATENCY.labels(method, route).observe(elapsed)

            settings: Settings | None = self.get_settings()
            if settings is not None and settings.request_log:
                headers = {}
                xff = []
                for k, v in scope.get("headers", []):
                    if k == b"x-forwarded-for":
                        xff.append(v.decode("latin-1"))
                    elif k == b"x-user-id":
                        headers["user"] = v.decode("latin-1")
                peer = (scope.get("client") or ("", 0))[0]
                ip = resolve_client_ip(peer, xff, settings.trusted_proxies)
                user = headers.get("user", "-")
                try:
                    user = str(uuid.UUID(user)) if user != "-" else "-"
                except ValueError:
                    user = "invalid"
                reqlog.info(
                    "method=%s path=%s status=%d ms=%.1f user=%s ip=%s",
                    method, scope["path"], status, elapsed * 1000, user, ip,
                )


def create_app(settings: Settings | None = None) -> FastAPI:
    state: dict[str, Any] = {"settings": settings}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        s = state["settings"] or load_settings()
        state["settings"] = s
        if not logging.getLogger().handlers:
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        logging.getLogger("ticketing").setLevel(logging.INFO)
        log.info("config %s node=%s", s.summary(), NODE)

        state["engine"] = db.create_engine(s)
        # D11: 연결·명령 1초, 재시도 없음 (redis-py 기본은 재시도 + 5초). 끊겨도 다음 명령에서 다시 연결한다
        state["redis"] = aioredis.Redis.from_url(
            s.redis_url,
            socket_connect_timeout=CONNECT_TIMEOUT_SECONDS,
            socket_timeout=COMMAND_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), 0),
            max_connections=64,
            decode_responses=True,
        )
        state["holds"] = HoldStore(state["redis"], s.lock_mode, s.hold_ttl_seconds)
        state["queue"] = QueueStore(state["redis"], s.queue_capacity, s.queue_rate_per_sec, s.queue_session_seconds)
        state["seat_cache"] = SeatStatusCache(
            state["redis"], compute_status, on_result=lambda kind: metrics.SEATS_CACHE.labels(kind).inc()
        )
        state["layout"] = {}
        state["schema_ready"] = False
        state["bg"] = set()
        # 스키마·시드는 배경에서 재시도: DB가 늦게 떠도 앱(/healthz)은 바로 뜬다
        init_task = asyncio.create_task(_init_schema_loop(state))
        try:
            yield
        finally:
            init_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await init_task
            await state["redis"].aclose()
            await state["engine"].dispose()

    app = FastAPI(title="concert-ticketing", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(RequestObserver, get_settings=lambda: state["settings"])

    @app.exception_handler(DependencyUnavailable)
    async def _dep_unavailable(request: Request, exc: DependencyUnavailable):
        metrics.DEPENDENCY_ERRORS.labels(exc.dependency).inc()
        return JSONResponse({"detail": "dependency unavailable", "dependency": exc.dependency}, status_code=503)

    def version_body() -> dict:
        s: Settings = state["settings"]
        # flags: 실행 중인 web의 실험 플래그를 측정 전에 확인하기 위함 (비밀 값 없음)
        return {
            "version": s.app_version,
            "node": NODE,
            "flags": {
                "lock_mode": s.lock_mode,
                "cache_enabled": s.cache_enabled,
                "queue_enabled": s.queue_enabled,
                "queue_capacity": s.queue_capacity,
                "queue_rate_per_sec": s.queue_rate_per_sec,
                "queue_session_seconds": s.queue_session_seconds,
                "queue_poll_seconds": s.queue_poll_seconds,
                "hold_ttl_seconds": s.hold_ttl_seconds,
            },
        }

    @app.get("/healthz")
    async def healthz() -> dict:
        # Redis·DB에 의존하지 않는다 (HAProxy 헬스체크 기준)
        return {"status": "ok"}

    @app.get("/")
    async def root() -> dict:
        return version_body()

    @app.get("/api/version")
    async def api_version() -> dict:
        # 1-1절 D2: HAProxy 경로 분리 뒤에도 프론트가 버전·node를 받는 경로
        return version_body()

    @app.get("/metrics")
    async def metrics_endpoint() -> Response:
        body, ctype = metrics.render()
        return Response(body, media_type=ctype)

    @app.get("/api/concerts")
    async def concerts() -> list[dict]:
        async with dependency("db"):
            return await db.list_concerts(state["engine"])

    async def get_layout(concert_id: int) -> dict | None:
        """배치는 바뀌지 않으므로 프로세스 안에 한 번 읽어 둔다. 응답 본문도 미리 직렬화."""
        cached = state["layout"].get(concert_id)
        if cached is not None:
            return cached
        async with dependency("db"):
            rows = await db.load_layout(state["engine"], concert_id)
        if not rows:
            return None
        body = json.dumps(
            {"concert_id": concert_id, "zones": list(ZONES), "seats": [list(r) for r in rows]},
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        entry = {
            "seat_ids": [r[0] for r in rows],
            "seat_set": frozenset(r[0] for r in rows),
            "hold_keys": [hold_key(concert_id, r[0]) for r in rows],
            "body": body,
        }
        state["layout"][concert_id] = entry
        return entry

    def not_found() -> JSONResponse:
        return JSONResponse({"detail": "concert not found"}, status_code=404)

    @app.get("/api/concerts/{concert_id}/layout")
    async def layout(concert_id: int) -> Response:
        entry = await get_layout(concert_id)
        if entry is None:
            return not_found()
        return Response(
            entry["body"],
            media_type="application/json",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    async def not_admitted(concert_id: int, user: str | None, route: str) -> JSONResponse | None:
        """대기열 입장 확인 (결정 2: 좌석 상태·선점만). 입장했으면 None, 아니면 403.
        Redis 오류는 503 (fail-closed, 결정 8). QUEUE_ENABLED=false면 확인하지 않는다."""
        if not state["settings"].queue_enabled:
            return None
        if user is not None:
            async with dependency("redis"):
                if await state["queue"].is_admitted(concert_id, user):
                    return None
        metrics.QUEUE_NOT_ADMITTED.labels(route).inc()
        return JSONResponse({"detail": "not admitted", "reason": "not_admitted"}, status_code=403)

    def queue_response(st: QueueStatus) -> JSONResponse:
        metrics.QUEUE_WAITING.set(st.waiting)
        metrics.QUEUE_ACTIVE.set(st.active)
        if st.admitted_wait_ms:
            metrics.QUEUE_ADMITTED.inc(len(st.admitted_wait_ms))
            for w in st.admitted_wait_ms:
                metrics.QUEUE_WAIT.observe(w / 1000)
        if st.state == "none":
            # 줄에 없음 (줄 서지 않았거나 입장 세션 만료) → 다시 줄 서기
            return JSONResponse({"detail": "not in queue", "reason": "not_in_queue"}, status_code=404)
        return JSONResponse(st.body(state["settings"].queue_poll_seconds))

    def queue_disabled_body() -> JSONResponse:
        # 대기열 꺼짐: 바로 입장한 것으로 답한다 (Redis 호출 없음)
        return JSONResponse(
            {
                "state": "admitted",
                "position": None,
                "join_seq": None,
                "admitted_at_ms": None,
                "poll_seconds": state["settings"].queue_poll_seconds,
                "queue_enabled": False,
            }
        )

    @app.post("/api/queue/{concert_id}/enter")
    async def queue_enter(concert_id: int, user: str = Depends(require_user)) -> JSONResponse:
        if await get_layout(concert_id) is None:
            return not_found()
        if not state["settings"].queue_enabled:
            return queue_disabled_body()
        async with dependency("redis"):
            st = await state["queue"].enter(concert_id, user)
        return queue_response(st)

    @app.get("/api/queue/{concert_id}/status")
    async def queue_status(concert_id: int, user: str = Depends(require_user)) -> JSONResponse:
        if await get_layout(concert_id) is None:
            return not_found()
        if not state["settings"].queue_enabled:
            return queue_disabled_body()
        async with dependency("redis"):
            st = await state["queue"].status(concert_id, user)
        return queue_response(st)

    async def compute_status(concert_id: int) -> tuple[str, str]:
        """DB 예매 좌석 + Redis 선점 키 MGET → (etag, 상태 문자열). 공연이 있는지는 호출 전에 확인한다."""
        entry = await get_layout(concert_id)
        async with dependency("db"):
            sold = await db.sold_seat_ids(state["engine"], concert_id)
        async with dependency("redis"):
            held = await state["redis"].mget(entry["hold_keys"])
        status = build_status(entry["seat_ids"], sold, held)
        return status_etag(status), status

    @app.get("/api/concerts/{concert_id}/seats")
    async def seat_status(concert_id: int, request: Request) -> Response:
        entry = await get_layout(concert_id)
        if entry is None:
            return not_found()
        denied = await not_admitted(concert_id, user_id_from(request), "seats")
        if denied is not None:
            return denied

        if state["settings"].cache_enabled:
            # 개선 후: Redis 스냅샷 (seatcache.py)
            async with dependency("redis"):
                etag, status = await state["seat_cache"].get(concert_id)
        else:
            # 개선 전: 요청마다 DB + Redis MGET
            etag, status = await compute_status(concert_id)

        headers = {"ETag": f'"{etag}"', "Cache-Control": "no-cache"}
        if etag_matches(request.headers.get("if-none-match"), etag):
            metrics.SEATS_RESPONSES.labels("304").inc()
            return Response(status_code=304, headers=headers)
        metrics.SEATS_RESPONSES.labels("200").inc()
        body = json.dumps({"concert_id": concert_id, "version": etag, "seats": status}, separators=(",", ":"))
        return Response(body, media_type="application/json", headers=headers)

    async def on_seat_change(concert_id: int) -> None:
        """선점·취소·확정 때 스냅샷 무효화 (CACHE_ENABLED=true). 실패해도 요청은 성공으로 둔다:
        이미 바뀐 상태는 스냅샷 TTL(1초) 뒤 반영된다."""
        if not state["settings"].cache_enabled:
            return
        try:
            await state["seat_cache"].invalidate(concert_id)
        except (RedisError, OSError) as e:
            log.warning("seat_cache_invalidate_failed error=%s", type(e).__name__)

    def background(coro) -> None:
        task = asyncio.create_task(coro)
        state["bg"].add(task)
        task.add_done_callback(state["bg"].discard)

    async def release_after_booking(hold: Hold) -> None:
        # 확정은 이미 끝났다. Redis 정리가 실패해도 응답에 영향을 주지 않는다
        # (좌석 상태는 S가 H보다 우선, 남은 키는 TTL로 사라짐)
        try:
            await state["holds"].release(hold)
        except (RedisError, OSError) as e:
            log.warning("hold_release_failed error=%s", type(e).__name__)
        await on_seat_change(hold.concert_id)

    async def after_booked(hold: Hold) -> None:
        """확정 성공 뒤 배경 작업: 선점 정리 + (대기열 켬) 퇴장·매진 판단.
        결제 응답·결제 기한(2.5초) 밖에서 실행한다. 실패해도 확정에는 영향 없음
        (퇴장 실패 → 세션 만료로 빠짐, 매진 표시 실패 → 다음 확정 때 다시 판단)."""
        await release_after_booking(hold)
        if not state["settings"].queue_enabled:
            return
        try:
            await state["queue"].leave(hold.concert_id, hold.user_id)
            entry = await get_layout(hold.concert_id)
            if entry is not None and await db.booking_count(state["engine"], hold.concert_id) >= len(entry["seat_ids"]):
                await state["queue"].mark_soldout(hold.concert_id)
        except (DependencyUnavailable, RedisError, SQLAlchemyError, OSError, TimeoutError) as e:
            log.warning("queue_after_booking_failed error=%s", type(e).__name__)

    @app.post("/api/holds")
    async def create_hold(req: HoldRequest, user: str = Depends(require_user)) -> JSONResponse:
        s: Settings = state["settings"]
        entry = await get_layout(req.concert_id)
        if entry is None:
            return not_found()
        if req.seat_id not in entry["seat_set"]:
            return JSONResponse({"detail": "seat not found"}, status_code=404)
        denied = await not_admitted(req.concert_id, user, "holds")
        if denied is not None:
            return denied

        async with dependency("db"):
            sold = await db.is_sold(state["engine"], req.concert_id, req.seat_id)
        if sold:
            metrics.HOLDS.labels(s.lock_mode, "conflict_sold").inc()
            return conflict("seat already booked", "sold")

        async with dependency("redis"):
            hold = await state["holds"].acquire(req.concert_id, req.seat_id, user)
        if hold is None:
            metrics.HOLDS.labels(s.lock_mode, "conflict_held").inc()
            return conflict("seat already held", "held")

        metrics.HOLDS.labels(s.lock_mode, "success").inc()
        await on_seat_change(req.concert_id)
        return JSONResponse(
            {
                "hold_id": hold.hold_id,
                "concert_id": hold.concert_id,
                "seat_id": hold.seat_id,
                "expires_at": hold.expires_at,
                "ttl_seconds": s.hold_ttl_seconds,
            },
            status_code=201,
        )

    @app.delete("/api/holds/{hold_id}")
    async def cancel_hold(hold_id: uuid.UUID, user: str = Depends(require_user)) -> Response:
        async with dependency("redis"):
            hold = await state["holds"].get(str(hold_id))
            if hold is None or hold.user_id != user:
                return JSONResponse({"detail": "hold not found"}, status_code=404)
            await state["holds"].release(hold)
        await on_seat_change(hold.concert_id)
        return Response(status_code=204)

    async def pay(hold_id: str, user: str) -> JSONResponse:
        """지시서 3-4 결제·확정 순서 + D12(같은 hold_id 재시도는 기존 예매 반환)."""
        s: Settings = state["settings"]
        mode = s.lock_mode

        async with dependency("db"):
            existing = await db.booking_by_hold(state["engine"], hold_id)
        if existing is not None:
            if existing[1] != user:
                return JSONResponse({"detail": "hold not found"}, status_code=404)
            metrics.PAYMENTS.labels(mode, "already_booked").inc()
            return JSONResponse({"booking_id": existing[0], "already_booked": True}, status_code=200)

        # 1. hold가 아직 있는지, 본인 것인지
        async with dependency("redis"):
            hold = await state["holds"].get(hold_id)
        if hold is None:
            metrics.PAYMENTS.labels(mode, "hold_expired").inc()
            return conflict("hold expired or not found", "hold_expired")
        if hold.user_id != user:
            return JSONResponse({"detail": "hold not found"}, status_code=404)

        # 2. 모의 결제 (지연·실패). 실패면 402, hold는 유지 → 타이머 안에서 다시 시도 가능
        if s.payment_delay_ms:
            await asyncio.sleep(s.payment_delay_ms / 1000)
        if s.payment_fail_rate > 0 and random.random() < s.payment_fail_rate:
            metrics.PAYMENTS.labels(mode, "payment_failed").inc()
            return JSONResponse({"detail": "payment failed", "reason": "payment_failed"}, status_code=402)

        # 3. 확정. 유니크 제약 (concert_id, seat_id)는 어떤 모드에서도 끄지 않는다
        booking_id = None
        async with dependency("db"):
            try:
                booking_id = await db.insert_booking(state["engine"], hold.concert_id, hold.seat_id, user, hold_id)
            except IntegrityError:
                booking_id = None
        if booking_id is None:
            # 같은 hold_id가 동시에 들어와 먼저 확정됐을 수 있다 (D12)
            async with dependency("db"):
                existing = await db.booking_by_hold(state["engine"], hold_id)
            if existing is not None and existing[1] == user:
                metrics.PAYMENTS.labels(mode, "already_booked").inc()
                return JSONResponse({"booking_id": existing[0], "already_booked": True}, status_code=200)
            metrics.BOOKING_UNIQUE_VIOLATIONS.labels(mode).inc()
            metrics.PAYMENTS.labels(mode, "seat_taken").inc()
            background(release_after_booking(hold))  # 내 선점 키 정리 (좌석 키는 내 값일 때만 지움)
            return conflict("seat already booked by another user", "seat_taken")

        # 4. 성공: hold 키 삭제·좌석 상태 갱신은 응답 뒤 배경에서 (기한 밖, 실패해도 확정에 영향 없음)
        metrics.PAYMENTS.labels(mode, "success").inc()
        background(after_booked(hold))
        return JSONResponse({"booking_id": booking_id}, status_code=201)

    @app.post("/api/payments")
    async def create_payment(req: PaymentRequest, user: str = Depends(require_user)) -> JSONResponse:
        # D11: 결제 전체 2.5초 기한. HAProxy(timeout server 3초)보다 먼저 답한다.
        # 기한을 넘기면 진행 중인 DB 작업은 취소되어 롤백된다. 확정 직후에 끊긴 경우는 D12 재시도가 기존 예매를 돌려준다
        try:
            async with asyncio.timeout(PAYMENT_DEADLINE_SECONDS):
                return await pay(str(req.hold_id), user)
        except TimeoutError:
            metrics.PAYMENTS.labels(state["settings"].lock_mode, "deadline").inc()
            return JSONResponse({"detail": "payment deadline exceeded", "dependency": "deadline"}, status_code=503)

    @app.get("/api/bookings")
    async def bookings(user: str = Depends(require_user)) -> list[dict]:
        async with dependency("db"):
            return await db.list_bookings(state["engine"], user)

    app.state.ticketing = state
    return app


async def _init_schema_loop(state: dict) -> None:
    delay = 1.0
    while True:
        try:
            seeded = await db.init_schema(state["engine"])
            state["schema_ready"] = True
            log.info("schema_ready seeded=%s", seeded)
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — 어떤 오류든 재시도. 메시지에 연결 정보가 섞일 수 있어 종류만 남긴다
            log.warning("schema_init_retry error=%s next_in=%.0fs", type(e).__name__, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10.0)


app = create_app()
