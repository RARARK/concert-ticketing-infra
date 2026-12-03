"""Sentinel 인식 Redis 연결 (5단계 결정 5, 기본 끔). 연결은 만들지 않고 설정·구성만 확인한다
(실제 승격 뒤 재연결은 로컬 Compose 임시 구성에서 확인: stage5-app-result.md)."""

import asyncio

import pytest
from redis.asyncio.sentinel import Sentinel, SentinelConnectionPool

from ticketing.config import ConfigError, load_settings, parse_sentinels
from ticketing.redisconn import create_redis

SECRET = "s3cr3t-pw"
SENTINEL_SECRET = "s3ntinel-pw"
BASE = {
    "DATABASE_URL": f"postgresql://ticketing:{SECRET}@db:5432/ticketing",
    "REDIS_URL": f"redis://:{SECRET}@redis:6379/2",
}


def test_sentinel_off_by_default():
    s = load_settings(BASE)
    assert s.redis_sentinels == () and s.redis_sentinel_master == "mymaster"
    h = create_redis(s)
    try:
        assert h.sentinel is None
        kw = h.client.connection_pool.connection_kwargs
        assert kw["host"] == "redis" and kw["db"] == 2 and kw["socket_timeout"] == 1.0
    finally:
        asyncio.run(h.aclose())


@pytest.mark.parametrize(
    "raw,want",
    [
        ("", ()),
        ("10.0.0.1:26379", (("10.0.0.1", 26379),)),
        (" a:1 , b:26379 ,", (("a", 1), ("b", 26379))),
        ("[::1]:26379", (("::1", 26379),)),
    ],
)
def test_parse_sentinels(raw, want):
    assert parse_sentinels(raw) == want


@pytest.mark.parametrize("raw", ["host", "host:", ":26379", "host:abc", "host:70000"])
def test_parse_sentinels_rejects(raw):
    with pytest.raises(ConfigError):
        parse_sentinels(raw)


@pytest.mark.parametrize("name", ["bad name", "a/b", "x" * 65])
def test_sentinel_master_name_validated(name):
    with pytest.raises(ConfigError):
        load_settings({**BASE, "REDIS_SENTINEL_MASTER": name})


def test_sentinel_mode_uses_url_auth_and_db_not_host():
    s = load_settings(
        {
            **BASE,
            "REDIS_SENTINELS": "192.168.0.21:26379,192.168.0.22:26379,192.168.0.11:26379",
            "REDIS_SENTINEL_MASTER": "ticketing",
            "REDIS_SENTINEL_PASSWORD": SENTINEL_SECRET,
        }
    )
    h = create_redis(s)
    try:
        assert isinstance(h.sentinel, Sentinel) and len(h.sentinel.sentinels) == 3
        pool = h.client.connection_pool
        assert isinstance(pool, SentinelConnectionPool) and pool.service_name == "ticketing"
        kw = pool.connection_kwargs
        assert kw["password"] == SECRET and kw["db"] == 2 and "host" not in kw
        assert kw["socket_timeout"] == 1.0 and kw["socket_connect_timeout"] == 1.0
        assert pool.max_connections == 64
        skw = h.sentinel.sentinels[0].connection_pool.connection_kwargs
        assert skw["password"] == SENTINEL_SECRET and skw["socket_timeout"] == 1.0
    finally:
        asyncio.run(h.aclose())


def test_secrets_not_in_repr_or_summary():
    s = load_settings({**BASE, "REDIS_SENTINELS": "h:26379", "REDIS_SENTINEL_PASSWORD": SENTINEL_SECRET})
    for text in (repr(s), s.summary()):
        assert SECRET not in text and SENTINEL_SECRET not in text
    assert "redis_sentinels=1" in s.summary()
