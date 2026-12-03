"""좌석 상태 조회 (지시서 3-5, CACHE_ENABLED).

- false (개선 전): 요청마다 DB 예매 좌석 + Redis 선점 키 1,000개 MGET으로 상태 문자열을 만든다
- true  (개선 후): 만든 결과를 Redis 스냅샷 `seats:{concert}`(TTL 1초)에 두고, 선점·취소·확정 때 지운다(무효화)

선점이 TTL로 풀리는 경우에는 무효화 신호가 없으므로 스냅샷 TTL(1초)이 반영 시간의 상한이 된다
(폴링 1.5초와 같은 수준, 지시서 3-5). 캐시가 늦어도 화면 반영만 늦고, 확정은 항상 DB 기준이다.

스냅샷이 만료되는 순간 요청이 몰려 모두 DB·MGET을 다시 하는 것(캐시 쇄도)을 막기 위해
worker 안에서는 같은 공연의 계산을 동시에 1번만 한다 (나머지는 그 결과를 기다림).
알려진 한계: 계산 도중에 무효화가 일어나면 계산이 끝난 뒤 이전 상태가 스냅샷으로 들어갈 수 있다 → 최대 TTL(1초) 동안 늦게 보임.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from redis.asyncio import Redis

SNAPSHOT_TTL_MS = 1000


def snapshot_key(concert_id: int) -> str:
    return f"seats:{concert_id}"


def encode(etag: str, status: str) -> str:
    return f"{etag}:{status}"


def decode(raw: str) -> tuple[str, str]:
    etag, _, status = raw.partition(":")
    return etag, status


class SeatStatusCache:
    def __init__(self, redis: Redis, compute: Callable[[int], Awaitable[tuple[str, str]]], on_result=None):
        """compute(concert_id) → (etag, status). on_result(kind)로 hit/miss를 센다."""
        self.redis = redis
        self.compute = compute
        self.on_result = on_result or (lambda kind: None)
        self._inflight: dict[int, asyncio.Future] = {}

    async def get(self, concert_id: int) -> tuple[str, str]:
        raw = await self.redis.get(snapshot_key(concert_id))
        if raw:
            self.on_result("hit")
            return decode(raw)

        fut = self._inflight.get(concert_id)
        if fut is not None:
            self.on_result("coalesced")
            return await asyncio.shield(fut)

        fut = asyncio.get_running_loop().create_future()
        self._inflight[concert_id] = fut
        try:
            self.on_result("miss")
            etag, status = await self.compute(concert_id)
            await self.redis.set(snapshot_key(concert_id), encode(etag, status), px=SNAPSHOT_TTL_MS)
            fut.set_result((etag, status))
            return etag, status
        except asyncio.CancelledError:
            if not fut.done():
                fut.cancel()
            raise
        except Exception as e:
            if not fut.done():
                fut.set_exception(e)
                fut.exception()  # 기다리는 쪽이 없어도 "처리되지 않은 예외" 경고가 나지 않게
            raise
        finally:
            self._inflight.pop(concert_id, None)

    async def invalidate(self, concert_id: int) -> None:
        await self.redis.delete(snapshot_key(concert_id))
