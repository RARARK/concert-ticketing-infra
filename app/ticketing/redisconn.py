"""Redis 연결 (D11 시간 제한) + Sentinel 인식 (5단계 결정 5, 기본 끔).

- REDIS_SENTINELS가 비어 있으면 지금처럼 REDIS_URL로 직접 연결 (4단계와 같음)
- 있으면 Sentinel에 마스터 주소를 물어 연결한다 (마스터 이름 REDIS_SENTINEL_MASTER).
  비밀번호·사용자·DB 번호는 REDIS_URL에서 읽고(호스트·포트는 무시), Sentinel 자체 비밀번호는 REDIS_SENTINEL_PASSWORD(선택).
  승격 뒤: 끊긴 연결·옛 마스터의 READONLY 응답은 그 요청만 실패(503, fail-closed)하고 다음 연결에서 새 마스터를 찾는다.
- REDIS_MASTER_CHECK_SECONDS>0 (6단계 C안, 기본 0=끔): worker마다 배경 작업이 N초마다 Sentinel에 마스터 주소를 묻고,
  바뀌었으면 풀을 정리한다. redis-py 8.2.0 async 풀은 연결을 새로 맺을 때만 주소를 묻고, 바뀌어도 쉬는 연결만 끊으며
  사용 중이던 연결은 옛 마스터에 연결된 채 풀로 돌려놓는다. 그래서 옛 마스터가 강등되기 전(약 10초) 쓰기가 옛 마스터로 가서
  사라진다 (stage6-app-result.md 1-2·1-3절). 이 작업은 그 구간을 N초 + Sentinel 전환 시간으로 줄인다.
연결 정보(URL·비밀번호)는 로그·예외 메시지에 넣지 않는다.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from urllib.parse import unquote, urlsplit

import redis.asyncio as aioredis
from redis.asyncio.retry import Retry
from redis.asyncio.sentinel import Sentinel
from redis.backoff import NoBackoff

from . import metrics
from .config import COMMAND_TIMEOUT_SECONDS, CONNECT_TIMEOUT_SECONDS, ConfigError, Settings

MAX_CONNECTIONS = 64

log = logging.getLogger("ticketing.redis")


def _common() -> dict:
    # D11: 연결·명령 1초, 재시도 없음 (redis-py 기본은 재시도 + 5초). 끊겨도 다음 명령에서 다시 연결한다
    return {
        "socket_connect_timeout": CONNECT_TIMEOUT_SECONDS,
        "socket_timeout": COMMAND_TIMEOUT_SECONDS,
        "retry": Retry(NoBackoff(), 0),
        "max_connections": MAX_CONNECTIONS,
        "decode_responses": True,
    }


def _url_auth(url: str) -> dict:
    """REDIS_URL에서 인증·DB 번호만 꺼낸다 (Sentinel 모드)."""
    u = urlsplit(url)
    out: dict = {}
    if u.username:
        out["username"] = unquote(u.username)
    if u.password:
        out["password"] = unquote(u.password)
    path = u.path.lstrip("/")
    if path:
        if not path.isdigit():
            raise ConfigError("REDIS_URL의 DB 번호가 숫자가 아니다")
        out["db"] = int(path)
    if u.scheme == "rediss":
        out["ssl"] = True
    return out


class MasterWatcher:
    """Sentinel 마스터 주소 주기 확인 (6단계 C안).

    redis-py 공개 API 밖: SentinelConnectionPool.master_address 속성을 직접 읽고 쓴다 (redis==8.2.0 기준,
    redis-py를 올리면 다시 확인). 나머지는 공개 메서드(discover_master, disconnect, get_connection_count,
    update_active_connections_for_reconnect)만 쓴다.
    """

    def __init__(self, sentinel: Sentinel, pool, service_name: str, interval: float):
        self.sentinel = sentinel
        self.pool = pool
        self.service_name = service_name
        self.interval = interval
        # 이 작업이 마지막으로 본 주소. 풀의 master_address는 새 연결이 먼저 바꿀 수 있으므로(그때 사용 중 연결은
        # 정리되지 않음) 비교는 이 값으로 한다
        self.last: tuple | None = None

    async def check_once(self) -> bool:
        """한 번 확인. 주소가 바뀌어 풀을 정리했으면 True. 질의 실패는 기록만 하고 지금 주소를 유지한다."""
        try:
            addr = tuple(await self.sentinel.discover_master(self.service_name))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # 질의 실패가 앱 요청을 막으면 안 된다 (MasterNotFoundError 포함)
            metrics.REDIS_MASTER_CHECK.labels("error").inc()
            log.warning("redis_master_check_failed error=%s", type(e).__name__)
            return False
        old = self.last
        self.last = addr
        if old is None or addr == old:
            if self.pool.master_address is None:
                self.pool.master_address = addr
            return False
        idle = self.pool.get_connection_count()[0][0]
        self.pool.master_address = addr
        # 쉬는 연결: 지금 끊는다 → 다음에 꺼낼 때 다시 연결하며 Sentinel에 물어 새 마스터로 간다
        await self.pool.disconnect(inuse_connections=False)
        # 사용 중인 연결: 지금 명령은 끝내고, 반납할 때 끊긴다 (release의 should_reconnect)
        await self.pool.update_active_connections_for_reconnect()
        in_use = self.pool.get_connection_count()[1][0]
        metrics.REDIS_MASTER_CHECK.labels("switch").inc()
        log.warning(
            "redis_master_switch old=%s:%s new=%s:%s idle_disconnected=%d in_use_marked=%d",
            old[0], old[1], addr[0], addr[1], idle, in_use,
        )
        return True

    async def run(self) -> None:
        while True:
            try:
                await self.check_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # 배경 작업은 죽지 않는다
                metrics.REDIS_MASTER_CHECK.labels("error").inc()
                log.warning("redis_master_check_failed error=%s", type(e).__name__)
            await asyncio.sleep(self.interval)


class RedisHandle:
    """앱이 쓰는 Redis 클라이언트와, Sentinel 모드면 Sentinel 연결(닫을 때 같이 닫음)."""

    def __init__(self, client: aioredis.Redis, sentinel: Sentinel | None, watcher: MasterWatcher | None = None):
        self.client = client
        self.sentinel = sentinel
        self.watcher = watcher
        self._watch_task: asyncio.Task | None = None

    def start(self) -> None:
        """실행 중인 이벤트 루프(앱 lifespan)에서 부른다. 확인이 꺼져 있으면 아무것도 만들지 않는다."""
        if self.watcher is not None and self._watch_task is None:
            self._watch_task = asyncio.create_task(self.watcher.run())

    async def aclose(self) -> None:
        if self._watch_task is not None:
            self._watch_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch_task
            self._watch_task = None
        await self.client.aclose()
        if self.sentinel is not None:
            for s in self.sentinel.sentinels:
                await s.aclose()


def create_redis(s: Settings) -> RedisHandle:
    if not s.redis_sentinels:
        return RedisHandle(aioredis.Redis.from_url(s.redis_url, **_common()), None)
    sentinel_kwargs = {
        "socket_connect_timeout": CONNECT_TIMEOUT_SECONDS,
        "socket_timeout": COMMAND_TIMEOUT_SECONDS,
        "decode_responses": True,
    }
    if s.redis_sentinel_password:
        sentinel_kwargs["password"] = s.redis_sentinel_password
    sentinel = Sentinel(list(s.redis_sentinels), sentinel_kwargs=sentinel_kwargs)
    client = sentinel.master_for(s.redis_sentinel_master, **_common(), **_url_auth(s.redis_url))
    watcher = None
    if s.redis_master_check_seconds > 0:
        watcher = MasterWatcher(sentinel, client.connection_pool, s.redis_sentinel_master, s.redis_master_check_seconds)
    return RedisHandle(client, sentinel, watcher)
