"""환경변수 설정 (지시서 3-1, 1-1절 D3·D4·D11).

연결 문자열(DATABASE_URL, REDIS_URL)에는 비밀번호가 들어 있으므로 로그·repr에 절대 넣지 않는다.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from typing import Mapping

# D11: Redis·DB 연결 1초, 명령 1초, 결제 API 전체 2.5초 (HAProxy timeout server 3초보다 먼저 응답)
CONNECT_TIMEOUT_SECONDS = 1.0
COMMAND_TIMEOUT_SECONDS = 1.0
PAYMENT_DEADLINE_SECONDS = 2.5

LOCK_MODES = ("none", "redis")
MASTER_CHECK_MAX_SECONDS = 60
_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


class ConfigError(ValueError):
    """설정값 오류. 메시지에 값 자체(특히 URL)는 넣지 않는다."""


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    v = raw.strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    raise ConfigError(f"{name}는 true/false여야 한다")


def _int(env: Mapping[str, str], name: str, default: int, minimum: int) -> int:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        v = int(raw.strip())
    except ValueError:
        raise ConfigError(f"{name}는 정수여야 한다") from None
    if v < minimum:
        raise ConfigError(f"{name}는 {minimum} 이상이어야 한다")
    return v


def _float(env: Mapping[str, str], name: str, default: float, lo: float, hi: float) -> float:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        v = float(raw.strip())
    except ValueError:
        raise ConfigError(f"{name}는 숫자여야 한다") from None
    if not lo <= v <= hi:
        raise ConfigError(f"{name}는 {lo}~{hi} 범위여야 한다")
    return v


def normalize_database_url(url: str) -> str:
    """D3: postgresql:// · postgres:// · postgresql+asyncpg:// 를 받아 asyncpg 드라이버 URL로 바꾼다."""
    for prefix in ("postgresql+asyncpg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix):]
    raise ConfigError("DATABASE_URL은 postgresql:// 형식이어야 한다")


def parse_trusted_proxies(raw: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """D4: 쉼표로 구분한 CIDR (주소만 쓰면 /32·/128)."""
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            raise ConfigError(f"TRUSTED_PROXIES 항목 형식 오류: {part}") from None
    return tuple(nets)


_SENTINEL_MASTER = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def parse_sentinels(raw: str) -> tuple[tuple[str, int], ...]:
    """REDIS_SENTINELS: 쉼표로 구분한 host:port (예: 192.168.0.21:26379,192.168.0.22:26379). 비면 () = Sentinel 안 씀."""
    out = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        host, sep, port = part.rpartition(":")
        if not sep or not host or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ConfigError(f"REDIS_SENTINELS 항목 형식 오류(host:port): {part}")
        out.append((host.strip("[]"), int(port)))
    return tuple(out)


@dataclass(frozen=True)
class Settings:
    app_version: str
    database_url: str = field(repr=False)
    redis_url: str = field(repr=False)
    lock_mode: str
    cache_enabled: bool
    queue_enabled: bool
    hold_ttl_seconds: int
    payment_delay_ms: int
    payment_fail_rate: float
    db_pool_size: int
    trusted_proxies: tuple = field(default=())
    request_log: bool = True
    # 대기열 (5단계 지시서 3-4, 결정 3). QUEUE_ENABLED=false면 쓰지 않는다
    queue_capacity: int = 200
    queue_rate_per_sec: int = 10
    queue_session_seconds: int = 600
    queue_poll_seconds: int = 5
    # Sentinel (5단계 결정 5, 기본 끔). 비어 있으면 REDIS_URL로 직접 연결. 비밀번호·DB 번호는 REDIS_URL에서 읽는다
    redis_sentinels: tuple = field(default=())
    redis_sentinel_master: str = "mymaster"
    redis_sentinel_password: str = field(default="", repr=False)
    # 마스터 주소 주기 확인 (6단계 C안). 0=끔(5단계와 같음), 1~60초. Sentinel 모드에서만 쓴다
    redis_master_check_seconds: int = 0

    def summary(self) -> str:
        """시작 로그 한 줄. 연결 문자열은 넣지 않는다 (지시서 3-1)."""
        return (
            f"version={self.app_version} lock_mode={self.lock_mode} cache_enabled={self.cache_enabled} "
            f"queue_enabled={self.queue_enabled} queue_capacity={self.queue_capacity} "
            f"queue_rate_per_sec={self.queue_rate_per_sec} queue_session_seconds={self.queue_session_seconds} "
            f"queue_poll_seconds={self.queue_poll_seconds} hold_ttl_seconds={self.hold_ttl_seconds} "
            f"redis_sentinels={len(self.redis_sentinels)} redis_sentinel_master={self.redis_sentinel_master} "
            f"redis_master_check_seconds={self.redis_master_check_seconds} "
            f"payment_delay_ms={self.payment_delay_ms} payment_fail_rate={self.payment_fail_rate} "
            f"db_pool_size={self.db_pool_size} trusted_proxies={','.join(str(n) for n in self.trusted_proxies)} "
            f"request_log={self.request_log} connect_timeout={CONNECT_TIMEOUT_SECONDS} "
            f"command_timeout={COMMAND_TIMEOUT_SECONDS} payment_deadline={PAYMENT_DEADLINE_SECONDS}"
        )


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    db_raw = env.get("DATABASE_URL", "").strip()
    if not db_raw:
        raise ConfigError("DATABASE_URL이 필요하다")
    redis_raw = env.get("REDIS_URL", "").strip()
    if not redis_raw:
        raise ConfigError("REDIS_URL이 필요하다")
    if not redis_raw.startswith(("redis://", "rediss://")):
        raise ConfigError("REDIS_URL은 redis:// 형식이어야 한다")

    lock_mode = env.get("LOCK_MODE", "redis").strip().lower() or "redis"
    if lock_mode not in LOCK_MODES:
        raise ConfigError("LOCK_MODE는 none 또는 redis여야 한다")

    master = env.get("REDIS_SENTINEL_MASTER", "").strip() or "mymaster"
    if not _SENTINEL_MASTER.match(master):
        raise ConfigError("REDIS_SENTINEL_MASTER는 영문·숫자·._- 1~64자여야 한다")

    check = _int(env, "REDIS_MASTER_CHECK_SECONDS", 0, 0)
    if check > MASTER_CHECK_MAX_SECONDS:
        raise ConfigError(f"REDIS_MASTER_CHECK_SECONDS는 0 또는 1~{MASTER_CHECK_MAX_SECONDS} 정수여야 한다")

    return Settings(
        app_version=env.get("APP_VERSION", "dev").strip() or "dev",
        database_url=normalize_database_url(db_raw),
        redis_url=redis_raw,
        lock_mode=lock_mode,
        cache_enabled=_bool(env, "CACHE_ENABLED", True),
        queue_enabled=_bool(env, "QUEUE_ENABLED", False),
        hold_ttl_seconds=_int(env, "HOLD_TTL_SECONDS", 300, 1),
        payment_delay_ms=_int(env, "PAYMENT_DELAY_MS", 300, 0),
        payment_fail_rate=_float(env, "PAYMENT_FAIL_RATE", 0.0, 0.0, 1.0),
        db_pool_size=_int(env, "DB_POOL_SIZE", 5, 1),
        trusted_proxies=parse_trusted_proxies(env.get("TRUSTED_PROXIES", "127.0.0.1/32")),
        request_log=_bool(env, "REQUEST_LOG", True),
        queue_capacity=_int(env, "QUEUE_CAPACITY", 200, 1),
        queue_rate_per_sec=_int(env, "QUEUE_RATE_PER_SEC", 10, 1),
        queue_session_seconds=_int(env, "QUEUE_SESSION_SECONDS", 600, 1),
        queue_poll_seconds=_int(env, "QUEUE_POLL_SECONDS", 5, 1),
        redis_sentinels=parse_sentinels(env.get("REDIS_SENTINELS", "")),
        redis_sentinel_master=master,
        redis_sentinel_password=env.get("REDIS_SENTINEL_PASSWORD", ""),
        redis_master_check_seconds=check,
    )
