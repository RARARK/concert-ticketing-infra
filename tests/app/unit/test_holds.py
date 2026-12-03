"""선점 상태 전이 (지시서 3-4, D5). 가짜 Redis로 두 모드의 차이와 남의 선점 보호를 확인한다."""

import asyncio

import pytest

from ticketing.holds import HoldStore, info_key


class FakeRedis:
    """HoldStore가 쓰는 명령만 흉내낸다 (TTL은 값만 기록)."""

    def __init__(self):
        self.data = {}
        self.ttl = {}

    async def get(self, k):
        return self.data.get(k)

    async def set(self, k, v, nx=False, ex=None):
        if nx and k in self.data:
            return None
        self.data[k] = v
        self.ttl[k] = ex
        return True

    async def delete(self, *keys):
        return sum(1 for k in keys if self.data.pop(k, None) is not None)

    def pipeline(self, transaction=False):
        redis = self

        class Pipe:
            def __init__(self):
                self.ops = []

            def set(self, *a, **kw):
                self.ops.append((a, kw))

            async def execute(self):
                return [await redis.set(*a, **kw) for a, kw in self.ops]

        return Pipe()

    def register_script(self, _src):
        async def compare_and_delete(keys, args):
            if self.data.get(keys[0]) == args[0]:
                del self.data[keys[0]]
                return 1
            return 0

        return compare_and_delete


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("mode", ["none", "redis"])
def test_acquire_sets_two_keys_with_ttl(mode):
    r = FakeRedis()
    store = HoldStore(r, mode, 30)
    h = run(store.acquire(1, 5, "u1"))
    assert h is not None
    assert r.data["hold:1:5"] == h.hold_id
    assert info_key(h.hold_id) in r.data
    assert r.ttl["hold:1:5"] == 30 and r.ttl[info_key(h.hold_id)] == 30
    got = run(store.get(h.hold_id))
    assert got == h


@pytest.mark.parametrize("mode", ["none", "redis"])
def test_second_hold_rejected_when_sequential(mode):
    # 순서대로 오면 두 모드 모두 두 번째는 거절 (none의 차이는 동시에 올 때만 드러남)
    store = HoldStore(FakeRedis(), mode, 30)
    assert run(store.acquire(1, 5, "u1")) is not None
    assert run(store.acquire(1, 5, "u2")) is None


def test_none_mode_race_both_succeed_and_overwrite():
    """none: 두 요청이 모두 GET을 마친 뒤 SET하면 둘 다 성공하고, 좌석 키는 뒤 사람 값으로 덮인다.
    두 사람 모두 자기 holdinfo를 가지므로 결제까지 진행한다 (D5) → DB 유니크 제약이 최종 방어선."""
    r = FakeRedis()
    store = HoldStore(r, "none", 30)
    gate = asyncio.Event()
    orig_get = r.get

    async def slow_get(k):
        v = await orig_get(k)
        await gate.wait()  # 두 요청이 모두 읽은 뒤에 쓰게 만든다 (테스트에서만 끼어들기 재현)
        return v

    r.get = slow_get

    async def scenario():
        t1 = asyncio.create_task(store.acquire(1, 5, "u1"))
        t2 = asyncio.create_task(store.acquire(1, 5, "u2"))
        await asyncio.sleep(0)
        gate.set()
        return await t1, await t2

    h1, h2 = run(scenario())
    assert h1 is not None and h2 is not None
    assert r.data["hold:1:5"] == h2.hold_id
    r.get = orig_get
    assert run(store.get(h1.hold_id)).user_id == "u1"
    assert run(store.get(h2.hold_id)).user_id == "u2"


def test_redis_mode_race_only_one():
    r = FakeRedis()
    store = HoldStore(r, "redis", 30)

    async def scenario():
        return await asyncio.gather(*(store.acquire(1, 5, f"u{i}") for i in range(20)))

    results = run(scenario())
    assert sum(1 for h in results if h is not None) == 1


def test_release_does_not_delete_others_seat_key():
    r = FakeRedis()
    store = HoldStore(r, "none", 30)
    h1 = run(store.acquire(1, 5, "u1"))
    # 다른 사람이 좌석 키를 덮어쓴 상황 (none 모드 경합)
    r.data["hold:1:5"] = "someone-else"
    run(store.release(h1))
    assert r.data["hold:1:5"] == "someone-else"
    assert info_key(h1.hold_id) not in r.data


def test_release_own_hold():
    r = FakeRedis()
    store = HoldStore(r, "redis", 30)
    h = run(store.acquire(1, 5, "u1"))
    run(store.release(h))
    assert "hold:1:5" not in r.data and info_key(h.hold_id) not in r.data
