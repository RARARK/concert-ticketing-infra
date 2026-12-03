import pytest

from ticketing.config import ConfigError, load_settings, normalize_database_url, parse_trusted_proxies

SECRET = "s3cr3t-pw"
BASE = {
    "DATABASE_URL": f"postgresql://ticketing:{SECRET}@db:5432/ticketing",
    "REDIS_URL": f"redis://:{SECRET}@redis:6379/0",
}


def test_defaults():
    s = load_settings(BASE)
    assert s.lock_mode == "redis"
    assert s.cache_enabled is True
    assert s.queue_enabled is False
    assert s.hold_ttl_seconds == 300
    assert s.payment_delay_ms == 300
    assert s.payment_fail_rate == 0.0
    assert s.db_pool_size == 5
    assert [str(n) for n in s.trusted_proxies] == ["127.0.0.1/32"]


@pytest.mark.parametrize(
    "url",
    ["postgresql://u:p@h:5432/d", "postgres://u:p@h:5432/d", "postgresql+asyncpg://u:p@h:5432/d"],
)
def test_database_url_normalized(url):
    # D3: 인프라는 postgresql:// 를 넘긴다
    assert normalize_database_url(url) == "postgresql+asyncpg://u:p@h:5432/d"


def test_database_url_other_scheme_rejected():
    with pytest.raises(ConfigError):
        normalize_database_url("mysql://u:p@h/d")


@pytest.mark.parametrize("missing", ["DATABASE_URL", "REDIS_URL"])
def test_required(missing):
    env = dict(BASE)
    del env[missing]
    with pytest.raises(ConfigError):
        load_settings(env)


@pytest.mark.parametrize(
    "key,value",
    [
        ("LOCK_MODE", "optimistic"),
        ("CACHE_ENABLED", "maybe"),
        ("HOLD_TTL_SECONDS", "0"),
        ("HOLD_TTL_SECONDS", "abc"),
        ("PAYMENT_FAIL_RATE", "1.5"),
        ("DB_POOL_SIZE", "0"),
        ("TRUSTED_PROXIES", "10.0.0.300/32"),
        ("REDIS_URL", "http://x"),
    ],
)
def test_invalid_values(key, value):
    with pytest.raises(ConfigError) as e:
        load_settings({**BASE, key: value})
    assert SECRET not in str(e.value)


def test_infra_values():
    # 인프라 app.env 형식: bool은 true/false, TRUSTED_PROXIES는 쉼표 CIDR
    s = load_settings(
        {
            **BASE,
            "LOCK_MODE": "none",
            "CACHE_ENABLED": "false",
            "QUEUE_ENABLED": "false",
            "TRUSTED_PROXIES": "127.0.0.1/32,192.168.0.1/32,192.168.0.11/32,192.168.0.12/32",
        }
    )
    assert s.lock_mode == "none" and s.cache_enabled is False
    assert len(s.trusted_proxies) == 4


def test_secrets_not_in_summary_or_repr():
    s = load_settings(BASE)
    assert SECRET not in s.summary()
    assert SECRET not in repr(s)
    assert "ticketing:" not in s.summary()


def test_trusted_proxies_bare_address():
    assert [str(n) for n in parse_trusted_proxies(" 127.0.0.1 , ,10.0.0.0/8")] == ["127.0.0.1/32", "10.0.0.0/8"]
