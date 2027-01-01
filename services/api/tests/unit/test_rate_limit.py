"""Unit tests for the API-local login/management rate limiter."""

from __future__ import annotations

import asyncio
import logging
import time
from uuid import UUID, uuid4

import pytest
from prometheus_client import REGISTRY
from pydantic import ValidationError

from app.config import Settings
from app.errors import ApiError, RateLimitError, ResponseOpts, envelope_response
from app.rate_limit import (
    RATE_LIMIT_DECISIONS,
    InMemoryRateLimiter,
    RateLimitLimits,
    RateLimitUnavailableError,
    RedisRateLimiter,
    RedisRateLimiterOptions,
    UnavailableRateLimiter,
    build_rate_limiter,
    management_bucket,
    peer_bucket_from_client,
    record_rate_limit_decision,
)

_BASE_MINUTE = 1_699_999_980  # aligned to a 60-second boundary
_RATE_LIMIT_ENV_VARS = (
    "REDIS_URL",
    "IBEX_API_REDIS_URL",
    "IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE",
    "IBEX_API_RATE_LIMIT_MANAGEMENT_PER_MINUTE",
    "IBEX_API_RATE_LIMIT_REDIS_TIMEOUT_MS",
)


@pytest.fixture(autouse=True)
def _isolate_rate_limit_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _RATE_LIMIT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


class _FakeScript:
    def __init__(self, outcomes: list[object] | None = None) -> None:
        self.outcomes = list(outcomes or [1])
        self.calls: list[tuple[list[str], list[object]]] = []

    async def __call__(self, *, keys: list[str], args: list[object]) -> object:
        self.calls.append((keys, args))
        outcome = self.outcomes.pop(0) if self.outcomes else 1
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            return await outcome()
        return outcome


class _FakeClient:
    def __init__(self, script: _FakeScript | None = None) -> None:
        self.script = script or _FakeScript()
        self.registered_scripts: list[str] = []
        self.close_calls = 0

    def register_script(self, lua: str) -> _FakeScript:
        self.registered_scripts.append(lua)
        return self.script

    async def aclose(self) -> None:
        self.close_calls += 1


def _decision_count(scope: str, outcome: str) -> float:
    value = REGISTRY.get_sample_value(
        "ibex_api_rate_limit_decisions_total",
        {"scope": scope, "outcome": outcome},
    )
    return float(value or 0.0)


def test_rate_limit_settings_defaults_env_names_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings()
    assert defaults.rate_limit_login_per_minute == 30
    assert defaults.rate_limit_management_per_minute == 600
    assert defaults.rate_limit_redis_timeout_ms == 250

    monkeypatch.setenv("IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE", "7")
    monkeypatch.setenv("IBEX_API_RATE_LIMIT_MANAGEMENT_PER_MINUTE", "900")
    monkeypatch.setenv("IBEX_API_RATE_LIMIT_REDIS_TIMEOUT_MS", "500")
    configured = Settings()
    assert configured.rate_limit_login_per_minute == 7
    assert configured.rate_limit_management_per_minute == 900
    assert configured.rate_limit_redis_timeout_ms == 500

    for kwargs in (
        {"rate_limit_login_per_minute": 0},
        {"rate_limit_login_per_minute": 1_000_001},
        {"rate_limit_management_per_minute": 0},
        {"rate_limit_management_per_minute": 1_000_001},
        {"rate_limit_redis_timeout_ms": 9},
        {"rate_limit_redis_timeout_ms": 5001},
    ):
        with pytest.raises(ValidationError):
            Settings(**kwargs)  # type: ignore[arg-type]

    description = Settings.model_fields["redis_url"].description or ""
    assert "fail closed" in description or "fail closed" in description.lower()
    assert "never logged" in description.lower()


def test_rate_limit_limits_and_unknown_scope() -> None:
    limits = RateLimitLimits(login_per_minute=2, management_per_minute=5)
    assert limits.limit_for("login") == 2
    assert limits.limit_for("management") == 5
    with pytest.raises(ValueError):
        limits.limit_for("other")


def test_peer_bucket_hashes_host_only_and_canonicalizes_ips() -> None:
    same_a = peer_bucket_from_client(("203.0.113.9", 1111))
    same_b = peer_bucket_from_client(("203.0.113.9", 2222))
    assert same_a == same_b
    assert len(same_a) == 32
    assert all(ch in "0123456789abcdef" for ch in same_a)
    assert "203.0.113.9" not in same_a
    assert peer_bucket_from_client(("203.0.113.10", 1111)) != same_a

    assert peer_bucket_from_client(None) == peer_bucket_from_client(("unknown", 0))
    assert peer_bucket_from_client(()) == peer_bucket_from_client(None)
    assert peer_bucket_from_client(("", 0)) == peer_bucket_from_client(None)
    assert peer_bucket_from_client(1234) == peer_bucket_from_client(None)
    assert peer_bucket_from_client((None, 0)) == peer_bucket_from_client(None)

    assert peer_bucket_from_client(("2001:0db8:0:0:0:0:0:1", 1)) == peer_bucket_from_client(
        ("2001:db8::1", 2)
    )
    assert peer_bucket_from_client(("fe80::1%eth0", 1)) == peer_bucket_from_client(
        ("fe80::1", 2)
    )
    assert peer_bucket_from_client(("::ffff:192.0.2.7", 1)) == peer_bucket_from_client(
        ("192.0.2.7", 2)
    )
    assert peer_bucket_from_client(("2001:DB8::1", 1)) == peer_bucket_from_client(
        ("[2001:db8::1]", 2)
    )
    assert peer_bucket_from_client((b"198.51.100.4", 1)) == peer_bucket_from_client(
        ("198.51.100.4", 2)
    )
    testclient = peer_bucket_from_client(("testclient", 50000))
    assert testclient == peer_bucket_from_client(("testclient", 1))
    assert testclient != peer_bucket_from_client(None)
    assert peer_bucket_from_client("testclient") == testclient


def test_management_bucket_canonicalizes_uuid() -> None:
    org = uuid4()
    assert management_bucket(org) == str(org)
    assert management_bucket(str(org).upper()) == str(org)
    assert management_bucket(UUID(str(org))) == str(org)
    with pytest.raises((ValueError, TypeError)):
        management_bucket("not-a-uuid")


async def test_in_memory_limiter_threshold_window_reset_and_isolation() -> None:
    now = _BASE_MINUTE + 10
    clock = [float(now)]
    limits = RateLimitLimits(login_per_minute=2, management_per_minute=1)
    limiter = InMemoryRateLimiter(limits=limits, clock=lambda: clock[0])
    other_app = InMemoryRateLimiter(limits=limits, clock=lambda: clock[0])

    first = await limiter.check("login", "peer-a")
    assert first.allowed is True
    assert first.remaining == 1
    assert first.retry_after_seconds == 50
    second = await limiter.check("login", "peer-a")
    assert second.allowed is True and second.remaining == 0
    third = await limiter.check("login", "peer-a")
    assert third.allowed is False and third.remaining == 0
    assert 1 <= third.retry_after_seconds <= 60
    # Separate app instance does not share the dev fallback counter.
    assert (await other_app.check("login", "peer-a")).allowed is True
    # Other buckets in the same snapshot are independent.
    assert (await limiter.check("login", "peer-b")).allowed is True
    assert (await limiter.check("management", "org-a")).allowed is True
    assert (await limiter.check("management", "org-a")).allowed is False

    clock[0] = float(_BASE_MINUTE + 60)
    reset = await limiter.check("management", "org-a")
    assert reset.allowed is True
    assert reset.remaining == 0
    await limiter.aclose()


async def test_in_memory_limiter_bounds_bucket_map_deterministically() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=2, management_per_minute=2),
        clock=lambda: float(_BASE_MINUTE),
        max_buckets=2,
    )
    assert (await limiter.check("login", "a")).allowed is True
    assert (await limiter.check("login", "b")).allowed is True
    assert len(limiter._counts) == 2
    # Adding a third bucket evicts the oldest inserted bucket and stays bounded.
    assert (await limiter.check("login", "c")).allowed is True
    assert len(limiter._counts) == 2
    assert ("login", "a") not in limiter._counts
    # Existing bucket enforcement keeps its fixed-window count.
    second_c = await limiter.check("login", "c")
    assert second_c.allowed is True and second_c.remaining == 0
    rejected_c = await limiter.check("login", "c")
    assert rejected_c.allowed is False
    # Re-adding an evicted bucket evicts the next oldest and resets its count.
    re_added_a = await limiter.check("login", "a")
    assert re_added_a.allowed is True and re_added_a.remaining == 1
    assert len(limiter._counts) == 2
    assert ("login", "b") not in limiter._counts
    assert ("login", "a") in limiter._counts


async def test_in_memory_limiter_validates_window_and_rejects_unknown_scope() -> None:
    with pytest.raises(ValueError):
        InMemoryRateLimiter(window_seconds=0)
    with pytest.raises(ValueError):
        InMemoryRateLimiter(max_buckets=0)
    limiter = InMemoryRateLimiter()
    with pytest.raises(ValueError):
        await limiter.check("bogus", "bucket")


def test_in_memory_limiter_a_close_is_a_noop_helper() -> None:
    # Explicitly exercises the async no-op close path used by runtime shutdown.
    asyncio.run(InMemoryRateLimiter().aclose())


async def test_redis_limiter_decision_keys_ttl_and_retry_after() -> None:
    script = _FakeScript([1, 2, 3])
    client = _FakeClient(script)
    now = _BASE_MINUTE + 50
    limiter = RedisRateLimiter(
        "redis://user:super-secret@redis.example:6379/0",
        options=RedisRateLimiterOptions(
            limits=RateLimitLimits(login_per_minute=2, management_per_minute=2),
            client=client,
            script=script,
            clock=lambda: float(now),
        ),
    )
    first = await limiter.check("login", "peer")
    assert first.allowed is True
    assert first.limit == 2
    assert first.remaining == 1
    assert first.retry_after_seconds == 10
    assert first.reset_unix == _BASE_MINUTE + 60
    keys, args = script.calls[0]
    assert keys == [f"ratelimit:api:login:peer:{_BASE_MINUTE // 60}"]
    assert args == [90]

    second = await limiter.check("login", "peer")
    assert second.allowed is True and second.remaining == 0
    third = await limiter.check("login", "peer")
    assert third.allowed is False and third.remaining == 0
    assert third.retry_after_seconds == 10

    default_org = management_bucket(uuid4())
    await limiter.check("management", default_org)
    assert script.calls[-1][0] == [
        f"ratelimit:{default_org}:api_management:{_BASE_MINUTE // 60}"
    ]

    custom = RedisRateLimiter(
        "redis://localhost:6379/0",
        options=RedisRateLimiterOptions(
            client=client,
            script=script,
            clock=lambda: float(_BASE_MINUTE),
            key_prefix="ratelimit:api",
            key_ttl_seconds=7,
            window_seconds=60,
            timeout_seconds=5.0,
        ),
    )
    custom_bucket = management_bucket(uuid4())
    await custom.check("management", custom_bucket)
    keys, args = script.calls[-1]
    assert keys == [
        f"ratelimit:api:{custom_bucket}:api_management:{_BASE_MINUTE // 60}"
    ]
    assert args == [7]
    # Unowned injected client is never closed by aclose.
    await limiter.aclose()
    await custom.aclose()
    assert client.close_calls == 0


@pytest.mark.parametrize(
    ("offset", "expected"),
    [(0, 60), (50, 10), (59, 1)],
)
async def test_redis_limiter_retry_after_cases(offset: int, expected: int) -> None:
    script = _FakeScript([2])
    limiter = RedisRateLimiter(
        "redis://localhost:6379/0",
        options=RedisRateLimiterOptions(
            client=_FakeClient(script),
            script=script,
            clock=lambda: float(_BASE_MINUTE + offset),
            limits=RateLimitLimits(login_per_minute=1, management_per_minute=1),
        ),
    )
    decision = await limiter.check("login", "peer")
    assert decision.allowed is False
    assert decision.retry_after_seconds == expected


async def test_redis_limiter_timeout_and_errors_become_unavailable() -> None:
    async def slow() -> int:
        await asyncio.sleep(5)
        return 1

    for outcome in (
        TimeoutError(),
        OSError("down"),
        ValueError("bad"),
        RuntimeError("unexpected"),
        slow,
    ):
        script = _FakeScript([outcome])
        limiter = RedisRateLimiter(
            "redis://localhost:6379/0",
            options=RedisRateLimiterOptions(
                client=_FakeClient(script),
                script=script,
                timeout_seconds=0.01,
            ),
        )
        with pytest.raises(RateLimitUnavailableError) as exc:
            await limiter.check("login", "peer")
        assert "redis://" not in str(exc.value)
        assert "localhost" not in str(exc.value)

    from redis.exceptions import RedisError

    script = _FakeScript([RedisError("boom")])
    limiter = RedisRateLimiter(
        "redis://localhost:6379/0",
        options=RedisRateLimiterOptions(client=_FakeClient(script), script=script),
    )
    with pytest.raises(RateLimitUnavailableError):
        await limiter.check("login", "peer")


async def test_redis_limiter_non_integer_script_result_is_unavailable() -> None:
    class _BadInt:
        def __int__(self) -> int:
            raise TypeError("not an integer")

    script = _FakeScript([_BadInt()])
    limiter = RedisRateLimiter(
        "redis://user:secret@localhost:6379/0",
        options=RedisRateLimiterOptions(
            client=_FakeClient(script),
            script=script,
        ),
    )
    with pytest.raises(RateLimitUnavailableError) as exc:
        await limiter.check("login", "peer")
    assert "secret" not in str(exc.value)
    assert "redis://" not in str(exc.value)


async def test_redis_limiter_cancelled_error_propagates() -> None:
    script = _FakeScript([asyncio.CancelledError()])
    limiter = RedisRateLimiter(
        "redis://localhost:6379/0",
        options=RedisRateLimiterOptions(client=_FakeClient(script), script=script),
    )
    with pytest.raises(asyncio.CancelledError):
        await limiter.check("login", "peer")


async def test_redis_limiter_malformed_url_and_no_url_are_unavailable() -> None:
    malformed = RedisRateLimiter("not-a-redis-url")
    with pytest.raises(RateLimitUnavailableError):
        await malformed.check("login", "peer")

    missing = RedisRateLimiter(None)
    with pytest.raises(RateLimitUnavailableError):
        await missing.check("login", "peer")

    with pytest.raises(ValueError):
        RedisRateLimiter(
            "redis://localhost:6379/0",
            options=RedisRateLimiterOptions(window_seconds=0),
        )


async def test_redis_limiter_lazy_owned_client_is_closed() -> None:
    script = _FakeScript([1])
    client = _FakeClient(script)
    limiter = RedisRateLimiter(
        "redis://user:super-secret@redis.example:6379/0",
        options=RedisRateLimiterOptions(
            clock=lambda: float(_BASE_MINUTE),
            key_ttl_seconds=5,
        ),
    )
    from unittest.mock import patch

    with patch("app.rate_limit.Redis.from_url", return_value=client) as from_url:
        decision = await limiter.check("login", "peer")
        assert decision.allowed is True
        kwargs = from_url.call_args.kwargs
        assert kwargs["decode_responses"] is True
        assert kwargs["socket_connect_timeout"] == limiter._timeout_seconds
        assert kwargs["socket_timeout"] == limiter._timeout_seconds
        assert kwargs["retry_on_timeout"] is False
        assert client.registered_scripts
    assert "super-secret" not in repr(limiter)
    assert "redis.example" not in repr(limiter)
    await limiter.aclose()
    assert client.close_calls == 1
    await limiter.aclose()
    assert client.close_calls == 1


async def test_unavailable_limiter_always_fails_closed() -> None:
    limiter = UnavailableRateLimiter()
    with pytest.raises(RateLimitUnavailableError):
        await limiter.check("login", "peer")
    await limiter.aclose()


def test_rate_limit_metrics_bounded_labels_and_counts() -> None:
    assert RATE_LIMIT_DECISIONS._labelnames == ("scope", "outcome")
    before_allowed = _decision_count("login", "allowed")
    before_rejected = _decision_count("management", "rejected")
    before_error = _decision_count("login", "error")
    record_rate_limit_decision("login", "allowed")
    record_rate_limit_decision("management", "rejected")
    record_rate_limit_decision("login", "error")
    assert _decision_count("login", "allowed") == before_allowed + 1
    assert _decision_count("management", "rejected") == before_rejected + 1
    assert _decision_count("login", "error") == before_error + 1
    with pytest.raises(ValueError):
        record_rate_limit_decision("org:123", "allowed")
    with pytest.raises(ValueError):
        record_rate_limit_decision("login", "203.0.113.1")


def test_build_rate_limiter_selects_and_logs_without_redis_url(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        dev = build_rate_limiter(Settings(environment="development"))
    assert isinstance(dev, InMemoryRateLimiter)
    assert "rate_limit_in_memory_dev" in caplog.text

    caplog.clear()
    with caplog.at_level(logging.ERROR):
        prod = build_rate_limiter(
            Settings(
                environment="staging",
                auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
                cookie_secure=True,
            )
        )
    assert isinstance(prod, UnavailableRateLimiter)
    assert "rate_limit_redis_not_configured" in caplog.text

    caplog.clear()
    secret_url = "redis://user:super-secret-password@redis.internal:6379/0"
    with caplog.at_level(logging.DEBUG):
        configured = build_rate_limiter(Settings(redis_url=secret_url))
    assert isinstance(configured, RedisRateLimiter)
    assert configured._limits.login_per_minute == 30
    assert configured._limits.management_per_minute == 600
    assert configured._timeout_seconds == 0.25
    assert "super-secret-password" not in caplog.text
    assert secret_url not in caplog.text
    assert "super-secret-password" not in repr(configured)


async def test_build_rate_limiter_forwards_injected_clock_to_in_memory_fallback() -> None:
    fixed = float(_BASE_MINUTE)
    limiter = build_rate_limiter(
        Settings(environment="development", rate_limit_login_per_minute=1),
        clock=lambda: fixed,
    )
    assert isinstance(limiter, InMemoryRateLimiter)
    decision = await limiter.check("login", "peer")
    assert decision.allowed is True
    assert decision.reset_unix == _BASE_MINUTE + 60
    assert decision.retry_after_seconds == 60

    default = build_rate_limiter(Settings(environment="development"))
    assert isinstance(default, InMemoryRateLimiter)
    assert default._clock is time.time
    default_decision = await default.check("login", "peer")
    assert default_decision.allowed is True


def test_rate_limit_error_is_canonical_and_retry_after_bounds() -> None:
    error = RateLimitError(message="too many", retry_after_seconds=0)
    assert error.code == "RATE_LIMITED"
    assert error.retry_after_seconds == 1

    from fastapi import Request
    from starlette.applications import Starlette

    from app.errors import api_error_handler

    app = Starlette()
    app.state.settings = Settings()
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [],
        "app": app,
        "client": ("testclient", 1),
        "server": ("test", 80),
    }
    request = Request(scope)
    response = api_error_handler(
        request, RateLimitError(message="slow down", retry_after_seconds=12)
    )
    assert response.status_code == 429
    assert response.headers["retry-after"] == "12"
    assert response.headers["x-request-id"]
    assert response.headers["x-request-id"] in response.body.decode()

    # Envelope headers are merged but cannot replace X-Request-ID.
    from app.reqid import set_current

    set_current("11111111-1111-4111-8111-111111111111")
    merged = envelope_response(
        code="SERVICE_DEGRADED",
        message="down",
        opts=ResponseOpts(
            headers=(("Retry-After", "5"), ("X-Request-ID", "attacker")),
        ),
    )
    assert merged.status_code == 503
    assert merged.headers["retry-after"] == "5"
    assert merged.headers["x-request-id"] == "11111111-1111-4111-8111-111111111111"

    degraded = api_error_handler(
        request, ApiError(code="SERVICE_DEGRADED", message="down")
    )
    assert degraded.status_code == 503
    assert "retry-after" not in degraded.headers
