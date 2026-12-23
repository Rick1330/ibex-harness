"""Real-Redis integration tests for API login and management rate limiting."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
import redis
from authclient.permissions import OPERATOR_METADATA_READ
from authclient.provider_credentials import FakeProviderCredentialManager
from authclient.revoke import NoopTokenRevoker
from authclient.tokens import FakeTokenManager
from fastapi.testclient import TestClient
from redis.asyncio import Redis as AsyncRedis

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.main import ApiRuntimeOverrides, create_app
from app.rate_limit import (
    RateLimitLimits,
    RedisRateLimiter,
    RedisRateLimiterOptions,
    management_bucket,
    peer_bucket_from_client,
)
from tests.unit.operator.conftest import CSRF_SECRET, HMAC_SECRET, operator_settings

pytestmark = pytest.mark.integration

_BASE_MINUTE = 1_699_999_980
_DEFAULT_REDIS_URL = "redis://127.0.0.1:6380/0"
_LOGIN_PATH = "/v1/operator/session/login"
_PAT_A = "ibex_pat_redis_a_12345"
_PAT_B = "ibex_pat_redis_b_12345"
_PAT_LOGIN = "ibex_pat_redis_login_12345"


def _redis_connect_timeout() -> float:
    return 1.0


@pytest.fixture
def redis_url() -> str:
    dedicated = os.environ.get("IBEX_API_TEST_REDIS_URL")
    if not dedicated and os.environ.get("CI"):
        pytest.fail(
            "IBEX_API_TEST_REDIS_URL is required in CI so the real-Redis "
            "rate-limit suite cannot silently skip"
        )
    explicit = dedicated or os.environ.get("REDIS_URL")
    url = explicit or _DEFAULT_REDIS_URL
    client = redis.Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=_redis_connect_timeout(),
        socket_timeout=_redis_connect_timeout(),
    )
    try:
        client.ping()
    except (redis.RedisError, OSError, ValueError) as exc:
        client.close()
        if explicit:
            pytest.fail(f"configured test Redis is unreachable ({type(exc).__name__})")
        pytest.skip("default local test Redis is unavailable")
    client.close()
    return url


def _cleanup_prefix(redis_url: str, prefix: str) -> None:
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    try:
        batch: list[str] = []
        for key in client.scan_iter(match=f"{prefix}:*"):
            batch.append(key)
            if len(batch) >= 100:
                client.delete(*batch)
                batch.clear()
        if batch:
            client.delete(*batch)
    finally:
        client.close()


def _scan_keys(redis_url: str, prefix: str) -> list[str]:
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    try:
        return list(client.scan_iter(match=f"{prefix}:*"))
    finally:
        client.close()


@pytest.fixture
def prefix(redis_url: str):
    value = f"ratelimit:api:test:{uuid.uuid4().hex}"
    try:
        yield value
    finally:
        _cleanup_prefix(redis_url, value)


def _async_client(url: str) -> AsyncRedis:
    return AsyncRedis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=_redis_connect_timeout(),
        socket_timeout=_redis_connect_timeout(),
        retry_on_timeout=False,
    )


def _settings(**overrides: object) -> Settings:
    base = {
        "database_url": None,
        "redis_url": None,
        "allowed_origins": "http://localhost:3100,https://operator.ibexharness.com",
        "auth_lifecycle_token": "test-auth-lifecycle-token-0123456789abcdef0123",
        "auth_issue_token": "test-auth-issue-token-0123456789abcdef01234567",
        "jwt_hmac_secret": HMAC_SECRET,
        "operator_cursor_secret": "cursor-secret-for-tests-32-bytes-min!!",
        "dashboard_csrf_secret": CSRF_SECRET,
        "cookie_secure": False,
        "cookie_samesite": "lax",
        "operator_feature_enabled": True,
        "environment": "development",
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
    }
    base.update(overrides)
    return operator_settings(**base)


class _CountingValidator(StaticTokenValidator):
    def __init__(self, tokens: dict[str, ValidateResult]) -> None:
        super().__init__(tokens)
        self.calls: list[str] = []

    async def validate(self, access_token: str) -> ValidateResult:
        self.calls.append(access_token)
        return await super().validate(access_token)


class _FakeSessionCM:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, *_exc: object) -> bool:
        return False


def _org_session_for_org(factory: object, org: str) -> _FakeSessionCM:
    del factory
    session = MagicMock()
    session.execute = AsyncMock(
        return_value=MagicMock(
            scalar_one_or_none=MagicMock(return_value=UUID(str(org)))
        )
    )
    return _FakeSessionCM(session)


def _build_app(settings: Settings, validator: StaticTokenValidator, limiter: object):
    return create_app(
        settings=settings,
        validator=validator,
        runtime=ApiRuntimeOverrides(
            token_revoker=NoopTokenRevoker(),
            token_manager=FakeTokenManager(),
            provider_credential_manager=FakeProviderCredentialManager(),
            rate_limiter=limiter,
        ),
    )


def _assert_keys_clean(
    redis_url: str,
    prefix: str,
    *,
    forbidden: list[str],
) -> list[str]:
    keys = _scan_keys(redis_url, prefix)
    assert keys
    for key in keys:
        for value in forbidden:
            assert value not in key, f"sensitive value leaked into key: {value!r}"
    return keys


async def test_real_redis_lua_boundary_and_ttl(redis_url: str, prefix: str) -> None:
    client = _async_client(redis_url)
    try:
        limiter = RedisRateLimiter(
            redis_url,
            options=RedisRateLimiterOptions(
                client=client,
                key_prefix=prefix,
                clock=lambda: float(_BASE_MINUTE),
                limits=RateLimitLimits(login_per_minute=2, management_per_minute=600),
                timeout_seconds=1.0,
            ),
        )
        first = await limiter.check("login", "peer-lua")
        second = await limiter.check("login", "peer-lua")
        third = await limiter.check("login", "peer-lua")
        assert first.allowed is True and first.remaining == 1
        assert second.allowed is True and second.remaining == 0
        assert third.allowed is False and third.remaining == 0
        assert third.retry_after_seconds == 60
        key = f"{prefix}:api:login:peer-lua:{_BASE_MINUTE // 60}"
        assert await client.get(key) == "3"
        ttl = await client.ttl(key)
        assert 0 < ttl <= 90
    finally:
        await client.aclose()


async def test_real_redis_key_expiry_and_window_reset_without_waiting(
    redis_url: str, prefix: str
) -> None:
    client = _async_client(redis_url)
    try:
        clock = [float(_BASE_MINUTE)]
        limiter = RedisRateLimiter(
            redis_url,
            options=RedisRateLimiterOptions(
                client=client,
                key_prefix=prefix,
                clock=lambda: clock[0],
                key_ttl_seconds=1,
                limits=RateLimitLimits(login_per_minute=5, management_per_minute=5),
                timeout_seconds=1.0,
            ),
        )
        first = await limiter.check("login", "peer-exp")
        assert first.allowed and first.remaining == 4
        key = f"{prefix}:api:login:peer-exp:{_BASE_MINUTE // 60}"
        assert 0 < await client.ttl(key) <= 1
        await asyncio.sleep(1.2)
        assert await client.get(key) is None
        after_expiry = await limiter.check("login", "peer-exp")
        assert after_expiry.allowed and after_expiry.remaining == 4

        before_reset = await limiter.check("login", "peer-window")
        assert before_reset.allowed and before_reset.remaining == 4
        clock[0] = float(_BASE_MINUTE + 60)
        after_reset = await limiter.check("login", "peer-window")
        assert after_reset.allowed and after_reset.remaining == 4
        next_key = f"{prefix}:api:login:peer-window:{(_BASE_MINUTE // 60) + 1}"
        assert await client.get(next_key) == "1"
    finally:
        await client.aclose()


@pytest.mark.parametrize(("total", "limit"), [(20, 5), (50, 10)])
async def test_real_redis_concurrent_checks_are_atomic_across_limiters(
    redis_url: str, prefix: str, total: int, limit: int
) -> None:
    clients = [_async_client(redis_url), _async_client(redis_url)]
    try:
        limiters = [
            RedisRateLimiter(
                redis_url,
                options=RedisRateLimiterOptions(
                    client=client,
                    key_prefix=prefix,
                    clock=lambda: float(_BASE_MINUTE),
                    limits=RateLimitLimits(login_per_minute=600, management_per_minute=limit),
                    timeout_seconds=2.0,
                ),
            )
            for client in clients
        ]
        bucket = management_bucket(uuid4())

        async def _check(index: int):
            return await limiters[index % 2].check("management", bucket)

        decisions = await asyncio.gather(*(_check(i) for i in range(total)))
        allowed = sum(1 for decision in decisions if decision.allowed)
        rejected = sum(1 for decision in decisions if not decision.allowed)
        assert allowed == limit
        assert rejected == total - limit
        key = f"{prefix}:{bucket}:api_management:{_BASE_MINUTE // 60}"
        assert int(await clients[0].get(key)) == total
        assert await clients[0].ttl(key) > 0
    finally:
        for client in clients:
            await client.aclose()


def test_http_login_over_threshold_shared_between_two_apps(
    redis_url: str, prefix: str
) -> None:
    org = uuid4()
    validator = _CountingValidator(
        {
            _PAT_LOGIN: ValidateResult(
                org_id=org,
                permissions=OPERATOR_METADATA_READ,
                user_id="user-login",
            )
        }
    )
    limits = RateLimitLimits(login_per_minute=2, management_per_minute=5)
    apps = []
    for _ in range(2):
        limiter = RedisRateLimiter(
            redis_url,
            options=RedisRateLimiterOptions(
                key_prefix=prefix,
                clock=lambda: float(_BASE_MINUTE),
                limits=limits,
                timeout_seconds=1.0,
            ),
        )
        apps.append(_build_app(_settings(), validator, limiter))

    with (
        TestClient(apps[0], client=("198.51.100.10", 41000)) as first_client,
        TestClient(apps[1], client=("198.51.100.10", 42000)) as second_client,
    ):
        first = first_client.post(_LOGIN_PATH, json={"pat": _PAT_LOGIN})
        second = second_client.post(_LOGIN_PATH, json={"pat": _PAT_LOGIN})
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        assert len(validator.calls) == 2
        rejected = first_client.post(_LOGIN_PATH, json={"pat": _PAT_LOGIN})
        assert rejected.status_code == 429
        assert rejected.json()["error"]["code"] == "RATE_LIMITED"
        assert rejected.headers["retry-after"] == "60"
        assert "set-cookie" not in rejected.headers
        assert len(validator.calls) == 2

    forbidden = [
        _PAT_LOGIN,
        "198.51.100.10",
        "cookie",
        "authorization",
        "@example.test",
    ]
    keys = _assert_keys_clean(redis_url, prefix, forbidden=forbidden)
    peer = peer_bucket_from_client(("198.51.100.10", 41000))
    expected = f"{prefix}:api:login:{peer}:{_BASE_MINUTE // 60}"
    assert expected in keys
    assert not any("198.51.100.10" in key for key in keys)


def _management_validator(org_a: UUID, org_b: UUID) -> StaticTokenValidator:
    return StaticTokenValidator(
        {
            _PAT_A: ValidateResult(
                org_id=org_a, permissions=OPERATOR_METADATA_READ, user_id="user-a"
            ),
            _PAT_B: ValidateResult(
                org_id=org_b, permissions=OPERATOR_METADATA_READ, user_id="user-b"
            ),
        }
    )


def _two_management_apps(redis_url: str, prefix: str, validator: StaticTokenValidator):
    limits = RateLimitLimits(login_per_minute=30, management_per_minute=2)
    apps = []
    for _ in range(2):
        limiter = RedisRateLimiter(
            redis_url,
            options=RedisRateLimiterOptions(
                key_prefix=prefix,
                clock=lambda: float(_BASE_MINUTE),
                limits=limits,
                timeout_seconds=1.0,
            ),
        )
        app = _build_app(_settings(), validator, limiter)
        app.state.api.session_factory = MagicMock()
        apps.append(app)
    return apps


def _spoofed_management_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_PAT_A}",
        "Cookie": "ibex_session=secret-cookie-value",
        "X-Forwarded-For": "203.0.113.50",
        "X-Real-IP": "203.0.113.51",
        "X-User-Email": "owner@example.test",
    }


def _assert_management_allowed(
    first_client: TestClient,
    second_client: TestClient,
    headers: dict[str, str],
    session_cm: MagicMock,
) -> None:
    one = first_client.get("/v1/tenant/ping", headers=headers)
    two = second_client.get("/v1/tenant/ping", headers=headers)
    assert one.status_code == 200, one.text
    assert two.status_code == 200, two.text
    assert session_cm.call_count == 2


def _assert_management_rejections(
    clients: tuple[TestClient, TestClient],
    org_b: UUID,
    headers: dict[str, str],
    session_cm: MagicMock,
) -> None:
    first_client, second_client = clients
    rejected = first_client.get(
        "/v1/tenant/ping",
        headers={**headers, "X-Forwarded-For": "198.51.100.99"},
    )
    assert rejected.status_code == 429
    assert rejected.headers["retry-after"] == "60"
    assert session_cm.call_count == 2
    org_b_response = second_client.get(
        "/v1/tenant/ping",
        headers={"Authorization": f"Bearer {_PAT_B}"},
    )
    assert org_b_response.status_code == 200
    # Path org B cannot redirect org A's exhausted token bucket.
    spoof_path = first_client.get(
        f"/v1/organizations/{org_b}",
        headers={**_headers_bearer(_PAT_A), "X-Org-Id": str(org_b)},
    )
    assert spoof_path.status_code == 429


def _assert_management_keys(
    redis_url: str, prefix: str, org_a: UUID, org_b: UUID
) -> None:
    forbidden = [
        _PAT_A,
        _PAT_B,
        "secret-cookie-value",
        "owner@example.test",
        "203.0.113.50",
        "203.0.113.51",
        "x-forwarded-for",
        "x-real-ip",
        "authorization",
        "cookie",
    ]
    keys = _assert_keys_clean(redis_url, prefix, forbidden=forbidden)
    bucket_a = management_bucket(org_a)
    assert f"{prefix}:{bucket_a}:api_management:{_BASE_MINUTE // 60}" in keys
    assert f"{prefix}:{management_bucket(org_b)}:api_management:{_BASE_MINUTE // 60}" in keys


def test_http_management_threshold_isolation_and_spoofed_headers(
    redis_url: str, prefix: str
) -> None:
    org_a, org_b = uuid4(), uuid4()
    validator = _management_validator(org_a, org_b)
    apps = _two_management_apps(redis_url, prefix, validator)
    with (
        patch("app.deps.session_with_org", side_effect=_org_session_for_org) as session_cm,
        TestClient(apps[0]) as first_client,
        TestClient(apps[1]) as second_client,
    ):
        headers = _spoofed_management_headers()
        _assert_management_allowed(first_client, second_client, headers, session_cm)
        _assert_management_rejections(
            (first_client, second_client), org_b, headers, session_cm
        )
    _assert_management_keys(redis_url, prefix, org_a, org_b)


def _headers_bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_http_unreachable_and_timeout_redis_fail_closed(
    redis_url: str, prefix: str
) -> None:
    org = uuid4()
    validator = _CountingValidator(
        {
            _PAT_A: ValidateResult(
                org_id=org, permissions=OPERATOR_METADATA_READ, user_id="user-a"
            )
        }
    )
    limits = RateLimitLimits(login_per_minute=5, management_per_minute=5)
    closed = RedisRateLimiter(
        "redis://127.0.0.1:1/0",
        options=RedisRateLimiterOptions(
            key_prefix=prefix,
            clock=lambda: float(_BASE_MINUTE),
            limits=limits,
            timeout_seconds=0.1,
        ),
    )
    with TestClient(_build_app(_settings(), validator, closed)) as client:
        started = time.perf_counter()
        login = client.post(_LOGIN_PATH, json={"pat": _PAT_A})
        management = client.get("/v1/tenant/ping", headers=_headers_bearer(_PAT_A))
        invalid = client.get("/v1/tenant/ping", headers=_headers_bearer("invalid-token"))
        elapsed = time.perf_counter() - started
    assert login.status_code == 503
    assert login.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert "retry-after" not in login.headers
    assert management.status_code == 503
    assert management.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert invalid.status_code == 401
    assert invalid.json()["error"]["code"] == "INVALID_TOKEN"
    assert elapsed < 3.0

    async def slow_script(*, keys, args):
        del keys, args
        await asyncio.sleep(5)
        return 1

    # Timeout occurs around the Redis script call; the store error is fail-closed.
    timeout_limiter = RedisRateLimiter(
        redis_url,
        options=RedisRateLimiterOptions(
            key_prefix=prefix,
            clock=lambda: float(_BASE_MINUTE),
            limits=limits,
            script=slow_script,
            timeout_seconds=0.05,
        ),
    )
    validator_timeout = _CountingValidator(
        {
            _PAT_A: ValidateResult(
                org_id=org, permissions=OPERATOR_METADATA_READ, user_id="user-a"
            )
        }
    )
    with TestClient(_build_app(_settings(), validator_timeout, timeout_limiter)) as client:
        started = time.perf_counter()
        response = client.post(_LOGIN_PATH, json={"pat": _PAT_A})
        elapsed = time.perf_counter() - started
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert elapsed < 1.5
    assert validator_timeout.calls == []


def test_cleanup_only_removes_owned_prefix_and_leaves_sentinel(redis_url: str) -> None:
    sentinel = f"ibex:test:sentinel:{uuid.uuid4().hex}"
    # Siblings under ratelimit:* catch an over-broad namespace/management delete.
    rate_limit_sentinel = f"ratelimit:api:test:{uuid.uuid4().hex}:sentinel"
    management_sentinel = f"ratelimit:{uuid.uuid4()}:api_management:1"
    own_prefix = f"ratelimit:api:test:{uuid.uuid4().hex}"
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    try:
        client.set(sentinel, "keep-me")
        client.set(rate_limit_sentinel, "keep-me-too")
        client.set(management_sentinel, "keep-me-three")
        client.set(f"{own_prefix}:api:login:example:1", "1")
        client.set(f"{own_prefix}:{uuid.uuid4()}:api_management:1", "1")
        _cleanup_prefix(redis_url, own_prefix)
        assert client.get(sentinel) == "keep-me"
        assert client.get(rate_limit_sentinel) == "keep-me-too"
        assert client.get(management_sentinel) == "keep-me-three"
        assert list(client.scan_iter(match=f"{own_prefix}:*")) == []
    finally:
        client.delete(sentinel, rate_limit_sentinel, management_sentinel)
        client.close()
