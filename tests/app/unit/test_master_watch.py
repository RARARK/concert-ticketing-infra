"""Redis 마스터 주소 주기 확인 (6단계 C안, REDIS_MASTER_CHECK_SECONDS). Redis·Sentinel 없이 돈다.
실제 페일오버 효과는 로컬 Compose 재현으로 확인 (stage6-app-result.md 5절)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from ticketing import metrics
from ticketing.config import ConfigError, load_settings
from ticketing.main import create_app
from ticketing.redisconn import MasterWatcher, create_redis

BASE = {
    "DATABASE_URL": "postgresql://u:p@127.0.0.1:1/db",
    "REDIS_URL": "redis://:pw@ignored:6379/0",
    "REDIS_SENTINELS": "127.0.0.1:1,127.0.0.1:2",
}
A = ("10.0.0.21", 6379)
B = ("10.0.0.22", 6379)


class FakeSentinel:
    """discover_master가 차례로 값을 돌려주거나 예외를 낸다."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    async def discover_master(self, name):
        self.calls += 1
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, BaseException):
            raise a
        return a


def _metric(result: str) -> float:
    return metrics.REDIS_MASTER_CHECK.labels(result)._value.get()


# --- 설정 -----------------------------------------------------------------


def test_off_by_default_no_watcher_no_task():
    s = load_settings(BASE)
    assert s.redis_master_check_seconds == 0
    h = create_redis(s)

    async def go():
        before = len(asyncio.all_tasks())
        h.start()
        after = len(asyncio.all_tasks())
        await h.aclose()
        return before, after

    before, after = asyncio.run(go())
    assert h.watcher is None and h._watch_task is None and before == after


def test_direct_mode_ignores_check_setting():
    s = load_settings({**BASE, "REDIS_SENTINELS": "", "REDIS_MASTER_CHECK_SECONDS": "1"})
    h = create_redis(s)
    assert h.sentinel is None and h.watcher is None
    asyncio.run(h.aclose())


@pytest.mark.parametrize("raw,want", [("", 0), ("0", 0), ("1", 1), (" 60 ", 60)])
def test_check_seconds_accepted(raw, want):
    assert load_settings({**BASE, "REDIS_MASTER_CHECK_SECONDS": raw}).redis_master_check_seconds == want


@pytest.mark.parametrize("raw", ["-1", "61", "1.5", "abc"])
def test_check_seconds_rejected(raw):
    with pytest.raises(ConfigError):
        load_settings({**BASE, "REDIS_MASTER_CHECK_SECONDS": raw})


def test_check_seconds_in_summary():
    s = load_settings({**BASE, "REDIS_MASTER_CHECK_SECONDS": "1"})
    assert "redis_master_check_seconds=1" in s.summary()
    h = create_redis(s)
    assert isinstance(h.watcher, MasterWatcher) and h.watcher.interval == 1
    asyncio.run(h.aclose())


# --- 주소 변경 시 풀 정리 ---------------------------------------------------


def _pool_with_connections():
    """실제 SentinelConnectionPool에 연결 객체 3개(쉬는 2, 사용 중 1)를 넣는다. 네트워크는 쓰지 않는다."""
    h = create_redis(load_settings({**BASE, "REDIS_MASTER_CHECK_SECONDS": "1"}))
    pool = h.client.connection_pool
    disconnected = []
    conns = [pool.make_connection() for _ in range(3)]
    for c in conns:

        async def fake_disconnect(*a, _c=c, **k):
            disconnected.append(_c)
            _c.reset_should_reconnect()

        c.disconnect = fake_disconnect
    pool._available_connections.extend(conns[:2])
    in_use = conns[2]
    pool._in_use_connections.add(in_use)
    return h, pool, conns[:2], in_use, disconnected


def test_switch_cleans_idle_and_marks_in_use(caplog):
    h, pool, idle, in_use, disconnected = _pool_with_connections()
    pool.master_address = A
    w = MasterWatcher(FakeSentinel(A, B), pool, "mymaster", 1)
    before = _metric("switch")

    async def go():
        first = await w.check_once()  # 처음 본 주소는 기준값만 잡는다
        switched = await w.check_once()
        assert pool.master_address == B
        assert set(disconnected) == set(idle)  # 쉬는 연결은 바로 끊김
        assert in_use not in disconnected and in_use.should_reconnect()  # 사용 중은 표시만
        await pool.release(in_use)  # 반납할 때 끊긴다
        assert in_use in disconnected
        await h.aclose()
        return first, switched

    with caplog.at_level("WARNING", logger="ticketing.redis"):
        first, switched = asyncio.run(go())
    assert (first, switched) == (False, True)
    assert _metric("switch") == before + 1
    line = next(r.getMessage() for r in caplog.records if "redis_master_switch" in r.getMessage())
    assert "old=10.0.0.21:6379 new=10.0.0.22:6379 idle_disconnected=2 in_use_marked=1" in line
    assert "pw" not in line


def test_same_address_touches_nothing():
    h, pool, idle, in_use, disconnected = _pool_with_connections()
    pool.master_address = A
    w = MasterWatcher(FakeSentinel(A), pool, "mymaster", 1)

    async def go():
        assert not await w.check_once()
        assert not await w.check_once()
        assert disconnected == [] and not in_use.should_reconnect() and pool.master_address == A
        await h.aclose()

    asyncio.run(go())


def test_switch_detected_even_if_pool_already_updated():
    """새 연결이 먼저 주소를 바꿨어도(그때 사용 중 연결은 정리 안 됨) 확인 작업이 사용 중 연결을 표시한다."""
    h, pool, idle, in_use, disconnected = _pool_with_connections()
    w = MasterWatcher(FakeSentinel(A, B), pool, "mymaster", 1)

    async def go():
        await w.check_once()
        pool.master_address = B  # redis-py get_master_address가 먼저 바꾼 상황
        assert await w.check_once()
        assert in_use.should_reconnect()
        await h.aclose()

    asyncio.run(go())


# --- 실패 처리 -------------------------------------------------------------


def test_query_failure_keeps_address_and_pool():
    h, pool, idle, in_use, disconnected = _pool_with_connections()
    pool.master_address = A
    w = MasterWatcher(FakeSentinel(A, ConnectionError("down"), TimeoutError()), pool, "mymaster", 1)
    before = _metric("error")

    async def go():
        assert not await w.check_once()
        assert not await w.check_once()
        assert not await w.check_once()
        assert w.last == A and pool.master_address == A and disconnected == []
        assert not in_use.should_reconnect()
        await h.aclose()

    asyncio.run(go())
    assert _metric("error") == before + 2


def test_background_task_survives_errors_and_stops_on_close():
    h = create_redis(load_settings({**BASE, "REDIS_MASTER_CHECK_SECONDS": "1"}))
    fake = FakeSentinel(RuntimeError("boom"))
    h.watcher.sentinel = fake
    h.watcher.interval = 0.01

    async def go():
        h.start()
        await asyncio.sleep(0.1)
        task = h._watch_task
        assert not task.done()  # 예외가 나도 계속 돈다
        await h.aclose()
        return task

    task = asyncio.run(go())
    assert fake.calls >= 3 and task.cancelled() and h._watch_task is None


def test_app_serves_while_sentinel_unreachable():
    """Sentinel에 닿지 않아도(질의 실패 반복) 앱은 뜨고 /healthz·/api/version이 응답한다. 종료도 깨끗하다."""
    s = load_settings({**BASE, "REDIS_MASTER_CHECK_SECONDS": "1"})
    with TestClient(create_app(s)) as c:
        assert c.get("/healthz").status_code == 200
        assert c.get("/api/version").status_code == 200
