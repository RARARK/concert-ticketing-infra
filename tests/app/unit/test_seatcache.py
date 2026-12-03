"""좌석 상태 스냅샷 캐시 (지시서 3-5): hit/miss, 무효화, 같은 worker 안 동시 계산 1번, 오류 전파."""

import asyncio

import pytest

from ticketing.seatcache import SNAPSHOT_TTL_MS, SeatStatusCache, decode, encode, snapshot_key


class FakeRedis:
    def __init__(self):
        self.data, self.px = {}, {}

    async def get(self, k):
        return self.data.get(k)

    async def set(self, k, v, px=None):
        self.data[k], self.px[k] = v, px
        return True

    async def delete(self, k):
        return 1 if self.data.pop(k, None) is not None else 0


def make(compute):
    kinds = []
    return SeatStatusCache(FakeRedis(), compute, on_result=kinds.append), kinds


def test_encode_decode():
    assert decode(encode("abc", "AHS")) == ("abc", "AHS")


def test_miss_then_hit_and_ttl():
    calls = []

    async def compute(cid):
        calls.append(cid)
        return "e1", "A" * 10

    cache, kinds = make(compute)

    async def scenario():
        assert await cache.get(1) == ("e1", "A" * 10)
        assert await cache.get(1) == ("e1", "A" * 10)

    asyncio.run(scenario())
    assert calls == [1]
    assert kinds == ["miss", "hit"]
    assert cache.redis.px[snapshot_key(1)] == SNAPSHOT_TTL_MS == 1000


def test_invalidate_forces_recompute():
    state = {"v": "A"}

    async def compute(cid):
        return state["v"], state["v"]

    cache, kinds = make(compute)

    async def scenario():
        assert (await cache.get(1))[1] == "A"
        state["v"] = "H"
        assert (await cache.get(1))[1] == "A"  # 무효화 전에는 스냅샷
        await cache.invalidate(1)
        assert (await cache.get(1))[1] == "H"

    asyncio.run(scenario())


def test_concurrent_misses_compute_once():
    calls = []

    async def compute(cid):
        calls.append(cid)
        await asyncio.sleep(0.05)
        return "e", "S"

    cache, kinds = make(compute)

    async def scenario():
        return await asyncio.gather(*(cache.get(1) for _ in range(50)))

    results = asyncio.run(scenario())
    assert calls == [1]
    assert all(r == ("e", "S") for r in results)
    assert kinds.count("miss") == 1 and kinds.count("coalesced") == 49


def test_error_propagates_to_waiters_and_is_not_cached():
    calls = []

    async def compute(cid):
        calls.append(cid)
        await asyncio.sleep(0.01)
        raise RuntimeError("db down")

    cache, _ = make(compute)

    async def scenario():
        return await asyncio.gather(*(cache.get(1) for _ in range(5)), return_exceptions=True)

    results = asyncio.run(scenario())
    assert all(isinstance(r, RuntimeError) for r in results)
    assert snapshot_key(1) not in cache.redis.data
    assert calls == [1]
