"""Redis 연결 (D11 시간 제한) + Sentinel 인식 (5단계 결정 5, 기본 끔).

- REDIS_SENTINELS가 비어 있으면 지금처럼 REDIS_URL로 직접 연결 (4단계와 같음)
- 있으면 Sentinel에 마스터 주소를 물어 연결한다 (마스터 이름 REDIS_SENTINEL_MASTER).
  비밀번호·사용자·DB 번호는 REDIS_URL에서 읽고(호스트·포트는 무시), Sentinel 자체 비밀번호는 REDIS_SENTINEL_PASSWORD(선택).
  승격 뒤: 끊긴 연결·옛 마스터의 READONLY 응답은 그 요청만 실패(503, fail-closed)하고 다음 연결에서 새 마스터를 찾는다.
연결 정보(URL·비밀번호)는 로그·예외 메시지에 넣지 않는다.
"""

from __future__ import annotations

from urllib.parse import unquote, urlsplit

import redis.asyncio as aioredis
from redis.asyncio.retry import Retry
from redis.asyncio.sentinel import Sentinel
from redis.backoff import NoBackoff

from .config import COMMAND_TIMEOUT_SECONDS, CONNECT_TIMEOUT_SECONDS, ConfigError, Settings

MAX_CONNECTIONS = 64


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


class RedisHandle:
    """앱이 쓰는 Redis 클라이언트와, Sentinel 모드면 Sentinel 연결(닫을 때 같이 닫음)."""

    def __init__(self, client: aioredis.Redis, sentinel: Sentinel | None):
        self.client = client
        self.sentinel = sentinel

    async def aclose(self) -> None:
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
    return RedisHandle(client, sentinel)
