"""HTTP and middleware tests for login rate limiting."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from authclient.permissions import OPERATOR_METADATA_READ
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.main import ApiRuntimeOverrides, create_app
from app.middleware.login_rate_limit import LOGIN_PATH, LoginRateLimitMiddleware
from app.rate_limit import (
    InMemoryRateLimiter,
    RateLimitDecision,
    RateLimitLimits,
    RateLimitUnavailableError,
    RedisRateLimiter,
    RedisRateLimiterOptions,
    build_rate_limiter,
    peer_bucket_from_client,
)
from tests.unit.operator.conftest import operator_settings

_BASE_MINUTE = 1_699_999_980
_PAT = "ibex_pat_login_secret_value_12345"


class _CountingValidator(StaticTokenValidator):
    def __init__(self, tokens: dict[str, ValidateResult], *, available: bool = True) -> None:
        super().__init__(tokens, available=available)
        self.calls: list[str] = []

    async def validate(self, access_token: str) -> ValidateResult:
        self.calls.append(access_token)
        return await super().validate(access_token)


def _validator() -> _CountingValidator:
    return _CountingValidator(
        {_PAT: ValidateResult(org_id=uuid4(), permissions=OPERATOR_METADATA_READ, user_id="u1")}
    )


@contextmanager
def _app_client(
    *,
    settings: Settings | None = None,
    limiter: object | None = None,
    validator: _CountingValidator | None = None,
    client: tuple[str, int] = ("testclient", 50000),
):
    cfg = settings or operator_settings(database_url=None)
    val = validator or _validator()
    runtime = (
        ApiRuntimeOverrides(rate_limiter=limiter) if limiter is not None else None
    )
    async def _close():
        return None

    fake_auth_client = MagicMock()
    fake_auth_client.aclose = AsyncMock(side_effect=_close)
    with (
        patch("authclient.revoke.GRPCTokenRevoker", return_value=fake_auth_client),
        patch("authclient.tokens.GRPCTokenManager", return_value=fake_auth_client),
        patch(
            "authclient.provider_credentials.GRPCProviderCredentialManager",
            return_value=fake_auth_client,
        ),
    ):
        app = create_app(settings=cfg, validator=val, runtime=runtime)
        with TestClient(app, client=client) as test_client:
            yield app, test_client, val


def _post_login(client: TestClient):
    return client.post(LOGIN_PATH, json={"pat": _PAT})


def _assert_429(resp, *, retry_after: str | None = None) -> dict:
    assert resp.status_code == 429, resp.text
    body = resp.json()["error"]
    assert body["code"] == "RATE_LIMITED"
    assert body["message"] == "login rate limit exceeded"
    assert body["request_id"] == resp.headers["x-request-id"]
    assert body["timestamp"]
    raw_retry = resp.headers.get("retry-after")
    assert raw_retry is not None
    assert raw_retry.isdigit()
    assert 1 <= int(raw_retry) <= 60
    if retry_after is not None:
        assert raw_retry == retry_after
    assert "set-cookie" not in resp.headers
    return body


def _metric_count(name: str, labels: dict[str, str]) -> float:
    return float(REGISTRY.get_sample_value(name, labels) or 0.0)


def test_login_threshold_boundary_rejects_before_validator_and_issuance() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=2, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter) as (_app, client, validator):
        first = _post_login(client)
        second = _post_login(client)
        assert first.status_code == 200 and second.status_code == 200
        assert len(validator.calls) == 2
        from app.routers import session as session_mod

        with patch.object(
            session_mod, "issue_token_opts", wraps=session_mod.issue_token_opts
        ) as issue:
            third = _post_login(client)
        _assert_429(third, retry_after="60")
        assert issue.call_count == 0
        assert len(validator.calls) == 2
        assert validator.calls == [_PAT, _PAT]


@pytest.mark.parametrize(
    ("offset", "expected"),
    [(0, "60"), (50, "10"), (59, "1")],
)
def test_login_retry_after_uses_injected_clock(offset: int, expected: str) -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE + offset),
    )
    with _app_client(limiter=limiter) as (_app, client, _validator):
        assert _post_login(client).status_code == 200
        rejected = _post_login(client)
    _assert_429(rejected, retry_after=expected)


def test_login_over_threshold_rejects_malformed_requests_before_parse() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter) as (_app, client, validator):
        assert _post_login(client).status_code == 200
        calls = len(validator.calls)
        bad_body = client.post(
            LOGIN_PATH,
            content=b"{not-json",
            headers={"Content-Type": "application/json"},
        )
        _assert_429(bad_body, retry_after="60")
        missing_type = client.post(LOGIN_PATH, content=b"something")
        _assert_429(missing_type, retry_after="60")
        empty = client.post(LOGIN_PATH)
        _assert_429(empty, retry_after="60")
        assert len(validator.calls) == calls


async def test_login_middleware_rejects_without_reading_body_or_calling_inner() -> None:
    class _RejectingLimiter:
        async def check(self, scope: str, bucket: str):
            del scope, bucket
            from app.rate_limit import RateLimitDecision

            return RateLimitDecision(
                allowed=False,
                limit=1,
                remaining=0,
                retry_after_seconds=17,
                reset_unix=_BASE_MINUTE + 60,
            )

        async def aclose(self) -> None:
            return None

    inner_calls: list[object] = []

    async def inner(scope, receive, send):
        inner_calls.append(scope)

    received: list[object] = []

    async def receive():
        received.append(object())
        return {"type": "http.request", "body": b"{}", "more_body": False}

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    middleware = LoginRateLimitMiddleware(
        inner,
        state=SimpleNamespace(
            rate_limiter=_RejectingLimiter(),
            settings=operator_settings(database_url=None),
        ),
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": LOGIN_PATH,
        "raw_path": LOGIN_PATH.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("192.0.2.10", 4444),
        "server": ("test", 80),
    }
    await middleware(scope, receive, send)
    assert inner_calls == []
    assert received == []
    start = next(msg for msg in sent if msg["type"] == "http.response.start")
    headers = {k.lower(): v for k, v in start["headers"]}
    assert start["status"] == 429
    assert headers[b"retry-after"] == b"17"
    assert b"set-cookie" not in headers


async def test_login_middleware_passes_through_non_login_requests() -> None:
    inner_calls: list[dict] = []

    async def inner(scope, receive, send):
        inner_calls.append(scope)

    limiter = MagicMock()
    limiter.check = MagicMock(side_effect=AssertionError("must not be called"))
    middleware = LoginRateLimitMiddleware(
        inner,
        state=SimpleNamespace(
            rate_limiter=limiter,
            settings=operator_settings(database_url=None),
        ),
    )

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        return None

    base = {
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "http",
        "path": LOGIN_PATH,
        "raw_path": LOGIN_PATH.encode(),
        "query_string": b"",
        "headers": [],
        "client": ("192.0.2.10", 4444),
        "server": ("test", 80),
    }
    for extra in (
        {"type": "lifespan"},
        {"type": "http", "method": "GET"},
        {"type": "http", "method": "POST", "path": "/health"},
        {"type": "http", "method": "POST", "path": LOGIN_PATH + "/"},
    ):
        await middleware({**base, **extra}, receive, send)
    assert len(inner_calls) == 4
    limiter.check.assert_not_called()


def test_login_ignores_forwarded_headers_and_shared_peers_share_bucket() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter, client=("10.1.2.3", 41000)) as (
        _app,
        client,
        _validator,
    ):
        first = client.post(
            LOGIN_PATH,
            json={"pat": _PAT},
            headers={
                "X-Forwarded-For": "203.0.113.1",
                "Forwarded": "for=203.0.113.2",
                "X-Real-IP": "203.0.113.3",
                "CF-Connecting-IP": "203.0.113.4",
            },
        )
        assert first.status_code == 200
        second = client.post(
            LOGIN_PATH,
            json={"pat": _PAT},
            headers={
                "X-Forwarded-For": "198.51.100.77",
                "Forwarded": "for=198.51.100.78",
                "X-Real-IP": "198.51.100.79",
                "CF-Connecting-IP": "198.51.100.80",
            },
        )
    _assert_429(second, retry_after="60")


def test_login_isolates_different_peers_and_ignores_source_port() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    # Same host, different source port: shared bucket.
    with _app_client(limiter=limiter, client=("198.51.100.5", 1111)) as (_, c1, _):
        assert _post_login(c1).status_code == 200
    with _app_client(limiter=limiter, client=("198.51.100.5", 2222)) as (_, c2, _):
        _assert_429(_post_login(c2), retry_after="60")
    # Different host gets its own bucket.
    with _app_client(limiter=limiter, client=("198.51.100.6", 1111)) as (_, c3, _):
        assert _post_login(c3).status_code == 200


def test_login_health_and_cors_preflight_not_counted() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter) as (_app, client, _validator):
        assert client.get("/health").status_code == 200
        preflight = client.options(
            LOGIN_PATH,
            headers={
                "Origin": "http://localhost:3100",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert preflight.status_code == 200
        assert _post_login(client).status_code == 200


def test_login_trailing_slash_and_unknown_paths_do_not_charge_login_bucket() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter) as (_app, client, validator):
        trailing = client.post(
            LOGIN_PATH + "/",
            json={"pat": _PAT},
            follow_redirects=False,
        )
        assert trailing.status_code in {307, 404, 405}
        unknown = client.post("/v1/operator/session/login-other", json={"pat": _PAT})
        assert unknown.status_code == 404
        assert validator.calls == []
        assert _post_login(client).status_code == 200


def test_login_dev_without_redis_uses_in_memory_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = operator_settings(
        database_url=None,
        redis_url=None,
        rate_limit_login_per_minute=1,
    )
    with caplog.at_level(logging.WARNING):
        limiter = build_rate_limiter(settings, clock=lambda: float(_BASE_MINUTE))
    assert isinstance(limiter, InMemoryRateLimiter)
    assert "rate_limit_in_memory_dev" in caplog.text
    with _app_client(settings=settings, limiter=limiter) as (_app, client, _validator):
        assert _post_login(client).status_code == 200
        rejected = _post_login(client)
        _assert_429(rejected, retry_after="60")


def test_login_non_dev_without_redis_fails_closed_503() -> None:
    settings = Settings(
        database_url=None,
        environment="staging",
        operator_feature_enabled=False,
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
        cookie_secure=True,
        allowed_origins="http://localhost:3100",
    )
    with _app_client(settings=settings) as (_app, client, validator):
        response = _post_login(client)
    assert response.status_code == 503
    body = response.json()["error"]
    assert body["code"] == "SERVICE_DEGRADED"
    assert "retry-after" not in response.headers
    assert validator.calls == []


def test_login_unavailable_redis_closed_port_and_timeout_bounded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_url = "redis://user:topsecret-redis-password@127.0.0.1:1/0"
    limiter = RedisRateLimiter(
        secret_url, options=RedisRateLimiterOptions(timeout_seconds=0.05)
    )
    with (
        caplog.at_level(logging.ERROR),
        _app_client(limiter=limiter) as (_app, client, validator),
    ):
        started = time.perf_counter()
        response = _post_login(client)
        elapsed = time.perf_counter() - started
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert "retry-after" not in response.headers
    assert elapsed < 2.0
    assert validator.calls == []
    assert "scope=login" in caplog.text
    assert "error_class=RateLimitUnavailableError" in caplog.text
    assert "topsecret-redis-password" not in caplog.text
    assert secret_url not in caplog.text

    async def slow_script(*, keys, args):
        del keys, args
        await asyncio.sleep(5)
        return 1

    fake_client = MagicMock()
    blackhole = RedisRateLimiter(
        "redis://localhost:6379/0",
        options=RedisRateLimiterOptions(
            client=fake_client,
            script=slow_script,
            timeout_seconds=0.02,
        ),
    )
    with _app_client(limiter=blackhole) as (_app, client, _validator):
        started = time.perf_counter()
        response = _post_login(client)
        elapsed = time.perf_counter() - started
    assert response.status_code == 503
    assert elapsed < 1.0


def test_login_429_keeps_security_headers_and_http_metrics() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter) as (_app, client, _validator):
        assert _post_login(client).status_code == 200
        before_other_429 = _metric_count(
            "ibex_api_http_requests_total",
            {"method": "POST", "path": "other", "status": "429"},
        )
        rejected = _post_login(client)
        after_other_429 = _metric_count(
            "ibex_api_http_requests_total",
            {"method": "POST", "path": "other", "status": "429"},
        )
    _assert_429(rejected, retry_after="60")
    assert rejected.headers["x-content-type-options"] == "nosniff"
    assert rejected.headers["cache-control"] == "no-store"
    assert rejected.headers["x-request-id"]
    assert after_other_429 == before_other_429 + 1


def test_login_logs_no_secrets_and_metrics_have_bounded_labels(
    caplog: pytest.LogCaptureFixture,
) -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with (
        caplog.at_level(logging.DEBUG),
        _app_client(limiter=limiter) as (_app, client, _validator),
    ):
        assert _post_login(client).status_code == 200
        rejected = _post_login(client)
    _assert_429(rejected, retry_after="60")
    for forbidden in (
        _PAT,
        "set-cookie",
        "ibex_pat_",
        "topsecret",
        "redis://",
    ):
        assert forbidden not in caplog.text
    from app.rate_limit import RATE_LIMIT_DECISIONS

    assert RATE_LIMIT_DECISIONS._labelnames == ("scope", "outcome")
    # Every observed sample carries only the fixed enum labels.
    for metric in RATE_LIMIT_DECISIONS.collect():
        for sample in metric.samples:
            scope = sample.labels.get("scope")
            outcome = sample.labels.get("outcome")
            assert scope in {"login", "management"}
            assert outcome in {"allowed", "rejected", "error"}


def test_login_unavailable_limiter_fails_closed() -> None:
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=RateLimitUnavailableError("down"))
    limiter.aclose = AsyncMock()
    with _app_client(limiter=limiter) as (_app, client, _validator):
        response = _post_login(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"


def test_login_over_limit_with_existing_cookie_preserves_cookie_jar() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    with _app_client(limiter=limiter) as (_app, client, _validator):
        assert _post_login(client).status_code == 200
        before = {cookie.name: cookie.value for cookie in client.cookies.jar}
        assert "ibex_session" in before
        rejected = _post_login(client)
        after = {cookie.name: cookie.value for cookie in client.cookies.jar}
    _assert_429(rejected, retry_after="60")
    assert after == before


def test_login_429_preserves_inbound_request_id_in_header_and_envelope() -> None:
    limiter = InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=1, management_per_minute=600),
        clock=lambda: float(_BASE_MINUTE),
    )
    inbound = "11111111-1111-4111-8111-111111111111"
    with _app_client(limiter=limiter) as (_app, client, _validator):
        assert _post_login(client).status_code == 200
        rejected = client.post(
            LOGIN_PATH,
            json={"pat": _PAT},
            headers={"X-Request-ID": inbound},
        )
    _assert_429(rejected, retry_after="60")
    assert rejected.headers["x-request-id"] == inbound
    assert rejected.json()["error"]["request_id"] == inbound


def test_login_unexpected_limiter_error_fails_closed_503(
    caplog: pytest.LogCaptureFixture,
) -> None:
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=RuntimeError("boom-secret"))
    limiter.aclose = AsyncMock()
    with (
        caplog.at_level(logging.ERROR),
        _app_client(limiter=limiter) as (_app, client, validator),
    ):
        response = _post_login(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert "retry-after" not in response.headers
    assert validator.calls == []
    assert "scope=login" in caplog.text
    assert "error_class=RuntimeError" in caplog.text
    assert "boom-secret" not in caplog.text


def test_login_non_integer_redis_result_fails_closed_503() -> None:
    class _BadInt:
        def __int__(self) -> int:
            raise TypeError("not an integer")

    async def bad_script(*, keys, args):
        del keys, args
        return _BadInt()

    fake_client = MagicMock()
    limiter = RedisRateLimiter(
        "redis://localhost:6379/0",
        options=RedisRateLimiterOptions(client=fake_client, script=bad_script),
    )
    with _app_client(limiter=limiter) as (_app, client, validator):
        response = _post_login(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert validator.calls == []


async def test_login_middleware_missing_scope_client_uses_unknown_bucket() -> None:
    allowed = RateLimitDecision(
        allowed=True,
        limit=1,
        remaining=0,
        retry_after_seconds=60,
        reset_unix=_BASE_MINUTE + 60,
    )
    rejected = RateLimitDecision(
        allowed=False,
        limit=1,
        remaining=0,
        retry_after_seconds=60,
        reset_unix=_BASE_MINUTE + 60,
    )
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=[allowed, rejected])
    inner_calls: list[object] = []

    async def inner(scope, receive, send):
        inner_calls.append(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    middleware = LoginRateLimitMiddleware(
        inner,
        state=SimpleNamespace(
            rate_limiter=limiter,
            settings=operator_settings(database_url=None),
        ),
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": LOGIN_PATH,
        "raw_path": LOGIN_PATH.encode(),
        "query_string": b"",
        "headers": [],
        "server": ("test", 80),
    }
    sent_one: list[dict] = []
    sent_two: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send_one(message):
        sent_one.append(message)

    async def send_two(message):
        sent_two.append(message)

    await middleware(scope, receive, send_one)
    assert inner_calls == [scope]
    await middleware(scope, receive, send_two)
    assert len(inner_calls) == 1
    status = next(msg["status"] for msg in sent_two if msg["type"] == "http.response.start")
    assert status == 429
    expected = peer_bucket_from_client(None)
    assert limiter.check.await_args_list[0].args == ("login", expected)
    assert limiter.check.await_args_list[1].args == ("login", expected)


async def test_login_missing_limiter_fails_closed_and_logs_error_class(
    caplog: pytest.LogCaptureFixture,
) -> None:
    inner_calls: list[object] = []

    async def inner(scope, receive, send):
        inner_calls.append(scope)

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    middleware = LoginRateLimitMiddleware(
        inner,
        state=SimpleNamespace(
            rate_limiter=None,
            settings=operator_settings(database_url=None),
        ),
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": LOGIN_PATH,
        "raw_path": LOGIN_PATH.encode(),
        "query_string": b"",
        "headers": [],
        "client": ("192.0.2.10", 4444),
        "server": ("test", 80),
    }
    with caplog.at_level(logging.ERROR):
        await middleware(scope, receive, send)
    assert inner_calls == []
    start = next(msg for msg in sent if msg["type"] == "http.response.start")
    assert start["status"] == 503
    headers = {k.lower(): v for k, v in start["headers"]}
    assert b"retry-after" not in headers
    assert "scope=login" in caplog.text
    assert "error_class=MissingLimiter" in caplog.text
