"""대기열 Lua (5단계 지시서 3-2·3-3, 6-1). 진짜 Redis가 필요하다 (Lua·TIME은 흉내낼 수 없음).

REDIS_TEST_URL이 없으면 건너뛴다 (CI). 로컬 Compose 예:
  REDIS_TEST_URL=redis://redis:6379/15  (앱이 쓰는 0번과 다른 DB 번호)
각 테스트는 자기 공연 번호의 queue:* 키만 지우고 쓴다.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from ticketing.queue import QueueStore, keys

URL = os.environ.get("REDIS_TEST_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="REDIS_TEST_URL 없음 (로컬 Compose에서만)")

CID = 9000  # 실제 공연(1)과 겹치지 않는 번호


def run(coro_fn, **queue_kw):
    """테스트마다 새 연결·깨끗한 키로 실행."""
    import redis.asyncio as aioredis

    async def main():
        r = aioredis.Redis.from_url(URL, decode_responses=True, max_connections=400)
        try:
            await r.delete(*keys(CID).values())
            q = QueueStore(r, **{"capacity": 200, "rate_per_sec": 1000, "session_seconds": 600, **queue_kw})
            return await coro_fn(q, r)
        finally:
            await r.delete(*keys(CID).values())
            await r.aclose()

    return asyncio.run(main())


def users(n):
    return [str(uuid.uuid4()) for _ in range(n)]


def test_capacity_limit():
    async def body(q, r):
        us = users(5)
        for u in us:
            await q.enter(CID, u)
        sts = [await q.status(CID, u) for u in us]
        assert [s.state for s in sts] == ["admitted"] * 3 + ["waiting"] * 2
        assert [s.position for s in sts[3:]] == [1, 2]
        assert sts[-1].active == 3 and sts[-1].waiting == 2

    run(body, capacity=3)


def test_rate_limit_token_bucket():
    async def body(q, r):
        us = users(10)
        for u in us:
            await q.enter(CID, u)
        first = await q.status(CID, us[-1])
        assert first.active == 2  # 버킷 초기값 = 초당 허용 수(2)
        await asyncio.sleep(1.1)
        second = await q.status(CID, us[-1])
        assert second.active == 4  # 1초 뒤 2명 더
        await asyncio.sleep(0.2)
        third = await q.status(CID, us[-1])
        assert third.active == 4  # 0.2초로는 토큰 1개가 안 참

    run(body, capacity=100, rate_per_sec=2)


def test_fifo_order_and_join_seq():
    async def body(q, r):
        us = users(6)
        seqs = []
        for u in us:
            seqs.append((await q.enter(CID, u)).join_seq)
        assert seqs == sorted(seqs) and len(set(seqs)) == 6
        order = []
        for _ in range(6):
            admitted = [u for u in us if u not in order and (await q.status(CID, u)).state == "admitted"]
            assert len(admitted) == 1
            order.append(admitted[0])
            await q.leave(CID, admitted[0])  # 확정 시 퇴장 → 다음 사람
        assert order == us

    run(body, capacity=1)


def test_enter_is_idempotent():
    async def body(q, r):
        a, b, c = users(3)
        await q.enter(CID, a)
        s1 = await q.enter(CID, b)
        await q.enter(CID, c)
        s2 = await q.enter(CID, b)
        assert s1.join_seq == s2.join_seq and s2.position == 1
        assert int(await r.get(keys(CID)["seq"])) == 3

    run(body, capacity=1)


def test_session_expiry_check_lua_and_removal():
    async def body(q, r):
        a, b = users(2)
        assert (await q.enter(CID, a)).state == "admitted"
        assert await q.is_admitted(CID, a)
        await q.enter(CID, b)
        await asyncio.sleep(1.2)
        # 아무도 상태 확인을 하지 않아 a가 active에 남아 있어도 입장 확인 Lua는 만료로 본다
        assert await r.zscore(keys(CID)["active"], a) is not None
        assert not await q.is_admitted(CID, a)
        # 다음 상태 확인에서 만료자 제거 → b 입장
        sb = await q.status(CID, b)
        assert sb.state == "admitted"
        assert await r.zscore(keys(CID)["active"], a) is None
        assert (await q.status(CID, a)).state == "none"  # 줄에 없음 → 다시 줄 서기

    run(body, capacity=1, session_seconds=1)


def test_leave_on_booking_frees_slot():
    async def body(q, r):
        a, b = users(2)
        await q.enter(CID, a)
        await q.enter(CID, b)
        assert (await q.status(CID, b)).state == "waiting"
        await q.leave(CID, a)
        assert not await q.is_admitted(CID, a)
        assert (await q.status(CID, b)).state == "admitted"

    run(body, capacity=1)


def test_admitted_at_and_wait_time_and_joined_cleanup():
    async def body(q, r):
        a, b = users(2)
        await q.enter(CID, a)
        await q.enter(CID, b)
        await asyncio.sleep(0.3)
        await q.leave(CID, a)
        sb = await q.status(CID, b)
        assert sb.state == "admitted" and sb.admitted_at_ms is not None
        assert len(sb.admitted_wait_ms) == 1 and 250 <= sb.admitted_wait_ms[0] < 2000
        exp = await r.zscore(keys(CID)["active"], b)
        assert sb.admitted_at_ms == int(exp) - 600_000  # 만료 시각 − 세션 길이
        assert not await r.hexists(keys(CID)["joined"], b)  # 대기 시간 계산 뒤 HDEL
        assert await r.hlen(keys(CID)["joined"]) == 0

    run(body, capacity=1)


def test_soldout():
    async def body(q, r):
        a, b, c = users(3)
        await q.enter(CID, a)
        await q.enter(CID, b)
        await q.mark_soldout(CID)
        sb = await q.status(CID, b)
        assert sb.state == "soldout" and sb.join_seq == 2
        assert await r.zscore(keys(CID)["wait"], b) is None  # 줄에서 빠짐
        assert (await q.enter(CID, c)).state == "soldout"  # 새로 줄 서지 않음
        assert await r.zcard(keys(CID)["wait"]) == 0
        assert (await q.status(CID, a)).state == "admitted"  # 이미 입장한 사람은 그대로

    run(body, capacity=1)


def test_concurrent_enter_never_exceeds_capacity():
    """여러 연결이 동시에 줄 서고 상태 확인해도 active ≤ 상한, 순번 중복 없음."""

    async def body(q, r):
        us = users(300)
        res = await asyncio.gather(*(q.enter(CID, u) for u in us))
        assert len({s.join_seq for s in res}) == 300
        await asyncio.gather(*(q.status(CID, u) for u in us))
        assert await r.zcard(keys(CID)["active"]) == 50
        assert await r.zcard(keys(CID)["wait"]) == 250

    run(body, capacity=50)


def test_clock_never_goes_backward():
    """Redis TIME이 뒤로 가도(VM 시계 보정) 입장 시각은 이전에 쓴 시각보다 작아지지 않는다 → 공정성 집계가 거짓 위반을 세지 않음."""

    async def body(q, r):
        sec, usec = await r.time()
        future = sec * 1000 + usec // 1000 + 5000  # 시계가 5초 뒤로 간 상황을 흉내: 마지막 시각을 5초 앞에 둔다
        await r.hset(keys(CID)["rate"], "clock", future)
        a = await q.enter(CID, users(1)[0])
        assert a.state == "admitted" and a.admitted_at_ms >= future

    run(body)
