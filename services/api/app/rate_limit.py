"""API-local fixed-window rate limiting for login and management traffic.

The limiter deliberately mirrors ``packages/ratelimit/window.go`` and the MCP
runtime's calendar-minute Lua script: INCR the window key and set the TTL on
the first increment so a counter can never exist without an expiry. Keys carry
only a scope, a derived bucket (pseudonymized peer or canonical org UUID), and
the window index — never raw IPs, PATs, cookies, org names, or headers.

Key naming keeps tenant-bearing management keys aligned with the repository
rate-limit convention (``ratelimit:{org_id}:{scope}:{window}``, org_id second
segment per ADR-0015 and ``packages/mcp_runtime``): the management key is
``ratelimit:{org_uuid}:api_management:{window}``. The login bucket has no
verified tenant before authentication, so it uses the explicitly documented
pre-auth global namespace ``ratelimit:api:login:{peer_digest}:{window}``.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from prometheus_client import Counter
from redis.asyncio import Redis

logger = logging.getLogger(__name__)

# Mirrors packages/ratelimit/window.go incrExpireLua exactly.
INCR_EXPIRE_LUA = """
local n = redis.call("INCR", KEYS[1])
if n == 1 then
  redis.call("EXPIRE", KEYS[1], ARGV[1])
end
return n
"""

DEFAULT_WINDOW_SECONDS = 60
DEFAULT_KEY_TTL_SECONDS = DEFAULT_WINDOW_SECONDS + 30
DEFAULT_KEY_PREFIX = "ratelimit"
LOGIN_SCOPE = "login"
MANAGEMENT_SCOPE = "management"
_VALID_SCOPES = frozenset({LOGIN_SCOPE, MANAGEMENT_SCOPE})
_VALID_OUTCOMES = frozenset({"allowed", "rejected", "error"})

# Bounded-cardinality metrics: fixed scope/outcome enums only. Nothing derived
# from the request (org, peer, path, method, header) is ever a label value.
RATE_LIMIT_DECISIONS = Counter(
    "ibex_api_rate_limit_decisions_total",
    "Management API rate-limit decisions",
    ["scope", "outcome"],
)


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int
    reset_unix: int


class RateLimitUnavailableError(Exception):
    """The configured rate-limit store could not answer a decision."""


@dataclass(frozen=True, slots=True)
class RateLimitLimits:
    """Per-scope fixed-window limits (requests per minute)."""

    login_per_minute: int = 30
    management_per_minute: int = 600

    def limit_for(self, scope: str) -> int:
        if scope == LOGIN_SCOPE:
            return self.login_per_minute
        if scope == MANAGEMENT_SCOPE:
            return self.management_per_minute
        raise ValueError(f"unknown rate-limit scope: {scope!r}")


@dataclass(frozen=True, slots=True)
class RedisRateLimiterOptions:
    """Tuning and test injection for :class:`RedisRateLimiter`."""

    limits: RateLimitLimits | None = None
    client: object | None = None
    script: object | None = None
    clock: Callable[[], float] = time.time
    window_seconds: int = DEFAULT_WINDOW_SECONDS
    key_ttl_seconds: int | None = None
    key_prefix: str = DEFAULT_KEY_PREFIX
    timeout_seconds: float = 0.25


class RateLimiter(Protocol):
    async def check(self, scope: str, bucket: str) -> RateLimitDecision: ...

    async def aclose(self) -> None: ...


def record_rate_limit_decision(scope: str, outcome: str) -> None:
    """Increment the bounded-label decision counter."""
    if scope not in _VALID_SCOPES:
        raise ValueError(f"unknown rate-limit scope: {scope!r}")
    if outcome not in _VALID_OUTCOMES:
        raise ValueError(f"unknown rate-limit outcome: {outcome!r}")
    RATE_LIMIT_DECISIONS.labels(scope=scope, outcome=outcome).inc()


def canonical_peer_host(client: object | None) -> str:
    """Return the canonical host portion of an ASGI client tuple."""
    return _canonical_peer_host(_client_host(client))


def peer_bucket_from_client(client: object | None) -> str:
    """Derive a deterministic pseudonymous peer bucket from ASGI ``client``.

    Only the host portion is used; the source port is ignored. Forwarding
    headers are never consulted because they are caller-controlled. IP
    addresses are canonicalized (zone stripped, IPv4-mapped IPv6 folded to
    IPv4, IPv6 compressed) and opaque hosts are used as-is; the result is
    hashed with an unkeyed SHA-256 truncated to 32 hex characters so the raw
    peer never appears in a Redis key. This is pseudonymization, not
    non-reversible secrecy: host addresses are a small, predictable space, so
    anyone holding the key can enumerate candidates. It exists to keep raw
    addresses out of keys/logs, not to protect against a party that can read
    the Redis keyspace.
    """
    canonical = canonical_peer_host(client)
    digest = hashlib.sha256(f"ibex-api-peer:{canonical}".encode()).hexdigest()
    return digest[:32]


def _raw_client_host(client: object | None) -> object | None:
    if client is None:
        return None
    if isinstance(client, (tuple, list)):
        return client[0] if client else None
    if isinstance(client, (str, bytes)):
        return client
    return None


def _normalize_client_host(raw: object) -> str | None:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    if not isinstance(raw, str):
        return None
    host = raw.strip()
    if not host:
        return None
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return host


def _client_host(client: object | None) -> str:
    host = _normalize_client_host(_raw_client_host(client))
    return host if host is not None else "unknown"


def _canonical_peer_host(host: str) -> str:
    if host.lower() == "unknown":
        return "unknown"
    address_text = host.split("%", 1)[0]
    try:
        address = ipaddress.ip_address(address_text)
    except ValueError:
        # Opaque transport hosts (for example TestClient's "testclient") stay
        # deterministic but are still hashed before use as a key segment.
        return host.lower()
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        return str(mapped)
    return str(address)


def management_bucket(org_id: UUID | str) -> str:
    """Return the canonical lowercase UUID string used as a management bucket."""
    return str(UUID(str(org_id)))


def _window_fields(
    now: float, window_seconds: int
) -> tuple[int, int, int]:
    window_id = int(now // window_seconds)
    reset_unix = (window_id + 1) * window_seconds
    retry_after = math.ceil(reset_unix - now)
    retry_after = max(1, min(window_seconds, retry_after))
    return window_id, reset_unix, retry_after


def _decision(
    *,
    count: int,
    limit: int,
    reset_unix: int,
    retry_after: int,
) -> RateLimitDecision:
    if count > limit:
        return RateLimitDecision(
            allowed=False,
            limit=limit,
            remaining=0,
            retry_after_seconds=retry_after,
            reset_unix=reset_unix,
        )
    return RateLimitDecision(
        allowed=True,
        limit=limit,
        remaining=max(0, limit - count),
        retry_after_seconds=retry_after,
        reset_unix=reset_unix,
    )


class RedisRateLimiter:
    """Fixed-window limiter backed by a shared Redis store."""

    def __init__(
        self,
        redis_url: str | None,
        *,
        options: RedisRateLimiterOptions | None = None,
    ) -> None:
        opts = options or RedisRateLimiterOptions()
        if opts.window_seconds < 1:
            raise ValueError("window_seconds must be positive")
        self._redis_url = redis_url
        self._limits = opts.limits or RateLimitLimits()
        self._client = opts.client
        self._owned = opts.client is None
        self._script = opts.script
        self._clock = opts.clock
        self._window_seconds = opts.window_seconds
        self._key_ttl_seconds = (
            opts.key_ttl_seconds
            if opts.key_ttl_seconds is not None
            else opts.window_seconds + 30
        )
        self._key_prefix = opts.key_prefix
        self._timeout_seconds = opts.timeout_seconds

    def __repr__(self) -> str:
        # Never expose the Redis URL (it may carry credentials).
        return f"RedisRateLimiter(prefix={self._key_prefix!r})"

    def _ensure_client(self) -> Any:
        if self._client is None:
            if not self._redis_url:
                raise ValueError("redis URL not configured")
            timeout = self._timeout_seconds
            self._client = Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=timeout,
                socket_timeout=timeout,
                retry_on_timeout=False,
            )
        return self._client

    def _key_for(self, scope: str, bucket: str, window_id: int) -> str:
        if scope == MANAGEMENT_SCOPE:
            # Repository convention: tenant org_id is the second key segment
            # (ADR-0015, packages/ratelimit, packages/mcp_runtime).
            return f"{self._key_prefix}:{bucket}:api_management:{window_id}"
        # Pre-auth global bucket: explicitly documented, no tenant identity yet.
        return f"{self._key_prefix}:api:login:{bucket}:{window_id}"

    async def check(self, scope: str, bucket: str) -> RateLimitDecision:
        limit = self._limits.limit_for(scope)
        now = float(self._clock())
        window_id, reset_unix, retry_after = _window_fields(now, self._window_seconds)
        key = self._key_for(scope, bucket, window_id)
        try:
            client = self._ensure_client()
            script = self._script
            if script is None:
                script = client.register_script(INCR_EXPIRE_LUA)
                self._script = script
            count = int(
                await asyncio.wait_for(
                    script(keys=[key], args=[self._key_ttl_seconds]),
                    timeout=self._timeout_seconds,
                )
            )
        except Exception as exc:
            raise RateLimitUnavailableError("rate limit unavailable") from exc
        return _decision(
            count=count,
            limit=limit,
            reset_unix=reset_unix,
            retry_after=retry_after,
        )

    async def aclose(self) -> None:
        if self._owned and self._client is not None:
            await self._client.aclose()
            self._client = None
            self._script = None


class InMemoryRateLimiter:
    """Per-app fixed-window limiter for development (not shared across pods)."""

    def __init__(
        self,
        *,
        limits: RateLimitLimits | None = None,
        clock: Callable[[], float] = time.time,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        max_buckets: int = 4096,
    ) -> None:
        if window_seconds < 1:
            raise ValueError("window_seconds must be positive")
        if max_buckets < 1:
            raise ValueError("max_buckets must be positive")
        self._limits = limits or RateLimitLimits()
        self._clock = clock
        self._window_seconds = window_seconds
        self._max_buckets = max_buckets
        self._window_id: int | None = None
        self._counts: dict[tuple[str, str], int] = {}

    async def check(self, scope: str, bucket: str) -> RateLimitDecision:
        limit = self._limits.limit_for(scope)
        now = float(self._clock())
        window_id, reset_unix, retry_after = _window_fields(now, self._window_seconds)
        if self._window_id != window_id:
            self._window_id = window_id
            self._counts.clear()
        cache_key = (scope, bucket)
        if cache_key not in self._counts and len(self._counts) >= self._max_buckets:
            # Deterministic FIFO eviction bounds memory for development fallback.
            self._counts.pop(next(iter(self._counts)))
        count = self._counts.get(cache_key, 0) + 1
        self._counts[cache_key] = count
        return _decision(
            count=count,
            limit=limit,
            reset_unix=reset_unix,
            retry_after=retry_after,
        )

    async def aclose(self) -> None:
        return None


class UnavailableRateLimiter:
    """Fail-closed limiter used outside development when Redis is not configured."""

    async def check(self, scope: str, bucket: str) -> RateLimitDecision:
        del scope, bucket
        await asyncio.sleep(0)
        raise RateLimitUnavailableError("rate limit unavailable")

    async def aclose(self) -> None:
        return None


def build_rate_limiter(
    settings: Any,
    *,
    clock: Callable[[], float] | None = None,
) -> RateLimiter:
    """Select the limiter for the configured deployment profile."""
    limits = RateLimitLimits(
        login_per_minute=int(settings.rate_limit_login_per_minute),
        management_per_minute=int(settings.rate_limit_management_per_minute),
    )
    timeout_seconds = int(settings.rate_limit_redis_timeout_ms) / 1000.0
    if settings.redis_url:
        return RedisRateLimiter(
            settings.redis_url,
            options=RedisRateLimiterOptions(
                limits=limits,
                timeout_seconds=timeout_seconds,
            ),
        )
    if settings.environment == "development":
        logger.warning(
            "rate_limit_in_memory_dev: Redis not configured; using per-process in-memory "
            "limiter (development only, not shared across instances)"
        )
        return InMemoryRateLimiter(
            limits=limits,
            clock=clock if clock is not None else time.time,
        )
    logger.error(
        "rate_limit_redis_not_configured: Redis is required for login and management "
        "rate limiting outside development; requests fail closed with 503"
    )
    return UnavailableRateLimiter()
