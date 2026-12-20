"""Org-scoped calendar-minute rate limiter tests."""

from __future__ import annotations

import logging
import time as real_time
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call
from uuid import UUID

import pytest
from prometheus_client import REGISTRY
from redis.exceptions import RedisError
from support import unique_metric_prefix, unregister_collectors

from mcp_runtime import ratelimit
from mcp_runtime.ratelimit import (
    INCR_EXPIRE_LUA,
    KEY_TTL_SECONDS,
    NoopRateLimiter,
    RateLimitMetrics,
    RateLimitResult,
    RedisCalendarMinuteRateLimiter,
    RedisLimiterConfig,
    build_rate_limit_metrics,
    parse_org_rpm_overrides,
    redis_key,
)

ORG = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
ORG_B = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
ORG_C = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")


class _Unavailable(RuntimeError):
    pass


def _fake_time(seconds: float, *perf_values: float) -> SimpleNamespace:
    ticks = iter(perf_values)
    perf_counter = (lambda: next(ticks)) if perf_values else real_time.perf_counter
    return SimpleNamespace(time=lambda: seconds, perf_counter=perf_counter)


def _make_limiter(
    *,
    script: AsyncMock | None = None,
    **overrides: Any,
) -> tuple[RedisCalendarMinuteRateLimiter[RateLimitResult], MagicMock, AsyncMock]:
    redis = MagicMock()
    script = script if script is not None else AsyncMock(return_value=1)
    redis.register_script.return_value = script
    redis.aclose = AsyncMock()
    config = RedisLimiterConfig(**{"key_scope": "mcp", "owned": False, **overrides})
    limiter = RedisCalendarMinuteRateLimiter(redis, config=config)
    return limiter, redis, script


def _span_factory(events: list[str]):
    @contextmanager
    def span(name: str) -> Iterator[None]:
        events.append(f"enter:{name}")
        try:
            yield None
        finally:
            events.append(f"exit:{name}")

    return span


def _metric_value(name: str) -> float:
    value = REGISTRY.get_sample_value(name)
    return float(value) if value is not None else 0.0


def test_constants_and_rate_limit_metrics_builder() -> None:
    assert KEY_TTL_SECONDS == 90
    assert 'redis.call("INCR", KEYS[1])' in INCR_EXPIRE_LUA
    assert 'redis.call("EXPIRE", KEYS[1], ARGV[1])' in INCR_EXPIRE_LUA
    assert "if n == 1 then" in INCR_EXPIRE_LUA

    prefix = unique_metric_prefix("mcp_runtime_rl")
    metrics = build_rate_limit_metrics(prefix=prefix, service="sample service")
    try:
        errors_metric = metrics.errors.describe()[0]
        rejected_metric = metrics.rejected.describe()[0]
        assert errors_metric.name == f"{prefix}_rate_limit_errors"
        assert errors_metric.documentation == "sample service rate-limit Redis failures"
        assert rejected_metric.name == f"{prefix}_rate_limit_rejected"
        assert rejected_metric.documentation == (
            "sample service calls rejected for exceeding org RPM"
        )
        assert metrics.duration is None
        metrics.errors.inc()
        metrics.rejected.inc(2)
        assert _metric_value(f"{prefix}_rate_limit_errors_total") == 1.0
        assert _metric_value(f"{prefix}_rate_limit_rejected_total") == 2.0
    finally:
        unregister_collectors(metrics.errors, metrics.rejected)


async def test_redis_success_with_built_metrics_without_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix = unique_metric_prefix("mcp_runtime_rl")
    metrics = build_rate_limit_metrics(prefix=prefix, service="test service")
    assert metrics.duration is None
    script = AsyncMock(return_value=1)
    limiter, _redis, _script = _make_limiter(
        script=script,
        default_rpm=5,
        metrics=metrics,
    )
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0, 10.0, 10.125))

    try:
        result = await limiter.check(ORG)
        assert result == RateLimitResult(
            allowed=True,
            limit=5,
            remaining=4,
            reset_unix=180,
        )
        assert _metric_value(f"{prefix}_rate_limit_errors_total") == 0.0
        assert _metric_value(f"{prefix}_rate_limit_rejected_total") == 0.0
    finally:
        unregister_collectors(metrics.errors, metrics.rejected)


async def test_noop_defaults_and_minute_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    limiter = NoopRateLimiter()
    monkeypatch.setattr(ratelimit, "time", _fake_time(119.9))
    first = await limiter.check(ORG)
    assert first == RateLimitResult(
        allowed=True,
        limit=120,
        remaining=120,
        reset_unix=120,
    )

    monkeypatch.setattr(ratelimit, "time", _fake_time(120.0))
    second = await limiter.check(ORG_B)
    assert second == RateLimitResult(
        allowed=True,
        limit=120,
        remaining=120,
        reset_unix=180,
    )


@pytest.mark.parametrize(("configured", "expected"), [(0, 1), (-7, 1), (5, 5)])
async def test_noop_clamps_default_rpm(configured: int, expected: int) -> None:
    limiter = NoopRateLimiter(default_rpm=configured)
    result = await limiter.check(ORG)
    assert (result.allowed, result.limit, result.remaining) == (True, expected, expected)


async def test_noop_uses_custom_result_factory() -> None:
    seen: list[dict[str, Any]] = []

    def factory(**kwargs: Any) -> dict[str, Any]:
        seen.append(kwargs)
        return kwargs

    limiter = NoopRateLimiter(default_rpm=7, result_factory=factory)
    result = await limiter.check(ORG)
    assert result["allowed"] is True
    assert result["limit"] == 7
    assert result["remaining"] == 7
    assert isinstance(result["reset_unix"], int)
    assert seen == [result]


def test_redis_key_explicit_and_current_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "time", _fake_time(1000.0))
    assert redis_key("scope", ORG, unix_minute=42) == f"ratelimit:{ORG}:scope:42"
    assert redis_key("scope", ORG) == f"ratelimit:{ORG}:scope:{1000 // 60}"


def test_registers_lua_script() -> None:
    _limiter, redis, _script = _make_limiter()
    redis.register_script.assert_called_once_with(INCR_EXPIRE_LUA)


async def test_redis_limiter_is_org_scoped_and_uses_calendar_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = AsyncMock(side_effect=[1, 2])
    limiter, _redis, _script = _make_limiter(script=script, default_rpm=5)
    monkeypatch.setattr(ratelimit, "time", _fake_time(179.9))

    before_boundary = await limiter.check(ORG)
    monkeypatch.setattr(ratelimit, "time", _fake_time(180.0))
    after_boundary = await limiter.check(ORG)

    assert before_boundary == RateLimitResult(
        allowed=True,
        limit=5,
        remaining=4,
        reset_unix=180,
    )
    assert after_boundary == RateLimitResult(
        allowed=True,
        limit=5,
        remaining=3,
        reset_unix=240,
    )
    assert script.await_args_list == [
        call(keys=[f"ratelimit:{ORG}:mcp:2"], args=[KEY_TTL_SECONDS]),
        call(keys=[f"ratelimit:{ORG}:mcp:3"], args=[KEY_TTL_SECONDS]),
    ]


async def test_redis_keys_do_not_share_across_orgs(monkeypatch: pytest.MonkeyPatch) -> None:
    script = AsyncMock(side_effect=[1, 1])
    limiter, _redis, _script = _make_limiter(script=script, key_scope="operator")
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0))

    await limiter.check(ORG)
    await limiter.check(ORG_B)

    keys = [call.kwargs["keys"] for call in script.await_args_list]
    assert keys == [
        [f"ratelimit:{ORG}:operator:2"],
        [f"ratelimit:{ORG_B}:operator:2"],
    ]
    assert keys[0] != keys[1]
    assert str(ORG) in keys[0][0]
    assert str(ORG_B) not in keys[0][0]
    assert str(ORG_B) in keys[1][0]


def test_redis_limiter_default_limit_override_and_clamping() -> None:
    limiter, _redis, _script = _make_limiter(
        default_rpm=0,
        org_overrides={ORG: 2, ORG_B: 0, ORG_C: 20},
    )
    assert limiter.effective_limit(ORG) == 2
    assert limiter.effective_limit(ORG_B) == 1
    assert limiter.effective_limit(ORG_C) == 20
    assert limiter.effective_limit(UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")) == 1


async def test_redis_limiter_allowed_boundary_and_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = AsyncMock(side_effect=[1, 3, 4])
    limiter, _redis, _script = _make_limiter(script=script, default_rpm=3)
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0))

    first = await limiter.check(ORG)
    at_limit = await limiter.check(ORG)
    over_limit = await limiter.check(ORG)

    assert first == RateLimitResult(allowed=True, limit=3, remaining=2, reset_unix=180)
    assert at_limit == RateLimitResult(allowed=True, limit=3, remaining=0, reset_unix=180)
    assert over_limit == RateLimitResult(allowed=False, limit=3, remaining=0, reset_unix=180)


@pytest.mark.parametrize("exc", [RedisError("down"), OSError("down")])
async def test_redis_error_fails_open_with_warning(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exc: Exception,
) -> None:
    prefix = unique_metric_prefix("mcp_runtime_rl")
    built = build_rate_limit_metrics(prefix=prefix, service="test service")
    durations: list[float] = []
    spans: list[str] = []
    metrics = RateLimitMetrics(
        errors=built.errors,
        rejected=built.rejected,
        duration=durations.append,
    )
    script = AsyncMock(side_effect=exc)
    limiter, _redis, _script = _make_limiter(
        script=script,
        default_rpm=5,
        metrics=metrics,
        span=_span_factory(spans),
        log_label="mcp test",
    )
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0, 10.0, 10.125))

    try:
        with caplog.at_level(logging.WARNING, logger="mcp_runtime.ratelimit"):
            result = await limiter.check(ORG)
        assert result == RateLimitResult(allowed=True, limit=5, remaining=5, reset_unix=180)
        assert _metric_value(f"{prefix}_rate_limit_errors_total") == 1.0
        assert _metric_value(f"{prefix}_rate_limit_rejected_total") == 0.0
        assert durations == [0.125]
        assert spans == ["enter:redis.rate_limit", "exit:redis.rate_limit"]
        assert "mcp test rate limit redis fail-open development exception" in caplog.text
        assert str(ORG) in caplog.text
        assert type(exc).__name__ in caplog.text
    finally:
        unregister_collectors(built.errors, built.rejected)


@pytest.mark.parametrize("exc", [RedisError("down"), OSError("down")])
async def test_redis_error_fails_closed_with_unavailable_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exc: Exception,
) -> None:
    prefix = unique_metric_prefix("mcp_runtime_rl")
    built = build_rate_limit_metrics(prefix=prefix, service="test service")
    durations: list[float] = []
    spans: list[str] = []
    metrics = RateLimitMetrics(
        errors=built.errors,
        rejected=built.rejected,
        duration=durations.append,
    )
    script = AsyncMock(side_effect=exc)
    limiter, _redis, _script = _make_limiter(
        script=script,
        default_rpm=5,
        fail_closed=True,
        unavailable_error=_Unavailable,
        metrics=metrics,
        span=_span_factory(spans),
        log_label="protected",
    )
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0, 10.0, 10.125))

    try:
        with (
            caplog.at_level(logging.WARNING, logger="mcp_runtime.ratelimit"),
            pytest.raises(_Unavailable) as excinfo,
        ):
            await limiter.check(ORG)
        assert excinfo.value.__cause__ is exc
        assert "rate limit redis fail-open" not in caplog.text
        assert _metric_value(f"{prefix}_rate_limit_errors_total") == 1.0
        assert _metric_value(f"{prefix}_rate_limit_rejected_total") == 0.0
        assert durations == [0.125]
        assert spans == ["enter:redis.rate_limit", "exit:redis.rate_limit"]
    finally:
        unregister_collectors(built.errors, built.rejected)


async def test_redis_limiter_records_rejection_metrics_and_span(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix = unique_metric_prefix("mcp_runtime_rl")
    built = build_rate_limit_metrics(prefix=prefix, service="test service")
    durations: list[float] = []
    spans: list[str] = []
    metrics = RateLimitMetrics(
        errors=built.errors,
        rejected=built.rejected,
        duration=durations.append,
    )
    script = AsyncMock(side_effect=[1, 4])
    limiter, _redis, _script = _make_limiter(
        script=script,
        default_rpm=3,
        metrics=metrics,
        span=_span_factory(spans),
    )
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0, 10.0, 10.125, 20.0, 20.5))

    try:
        allowed = await limiter.check(ORG)
        rejected = await limiter.check(ORG_B)
        assert allowed.allowed is True
        assert rejected.allowed is False
        assert _metric_value(f"{prefix}_rate_limit_errors_total") == 0.0
        assert _metric_value(f"{prefix}_rate_limit_rejected_total") == 1.0
        assert durations == [0.125, 0.5]
        assert spans == [
            "enter:redis.rate_limit",
            "exit:redis.rate_limit",
            "enter:redis.rate_limit",
            "exit:redis.rate_limit",
        ]
    finally:
        unregister_collectors(built.errors, built.rejected)


@pytest.mark.parametrize("fail_closed", [False, True])
async def test_redis_error_without_metrics_preserves_failure_mode(
    monkeypatch: pytest.MonkeyPatch,
    fail_closed: bool,
) -> None:
    script = AsyncMock(side_effect=RedisError("down"))
    limiter, _redis, _script = _make_limiter(
        script=script,
        default_rpm=4,
        fail_closed=fail_closed,
        unavailable_error=_Unavailable,
        metrics=None,
    )
    monkeypatch.setattr(ratelimit, "time", _fake_time(125.0, 10.0, 10.125))

    if fail_closed:
        with pytest.raises(_Unavailable) as excinfo:
            await limiter.check(ORG)
        assert isinstance(excinfo.value.__cause__, RedisError)
    else:
        result = await limiter.check(ORG)
        assert result == RateLimitResult(
            allowed=True,
            limit=4,
            remaining=4,
            reset_unix=180,
        )


async def test_aclose_closes_only_owned_redis() -> None:
    owned, owned_redis, _script = _make_limiter(owned=True)
    await owned.aclose()
    owned_redis.aclose.assert_awaited_once_with()

    unowned, unowned_redis, _script = _make_limiter(owned=False)
    await unowned.aclose()
    unowned_redis.aclose.assert_not_awaited()


def test_parse_org_rpm_overrides_whitespace_multiple_and_empty() -> None:
    assert parse_org_rpm_overrides("") == {}
    assert parse_org_rpm_overrides("  \n\t ") == {}
    assert parse_org_rpm_overrides(" , , ") == {}
    assert parse_org_rpm_overrides(f" {ORG}= 10 , {ORG_B}=20 ") == {ORG: 10, ORG_B: 20}


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("not-a-pair", "expected uuid=rpm"),
        ("=10", "invalid org UUID"),
        ("nope=10", "invalid org UUID"),
        (f"{ORG}=", "invalid RPM"),
        (f"{ORG}=not-int", "invalid RPM"),
        (f"{ORG}=0", "invalid RPM"),
        (f"{ORG}=-1", "invalid RPM"),
    ],
)
def test_parse_org_rpm_overrides_rejects_invalid(raw: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        parse_org_rpm_overrides(raw)
