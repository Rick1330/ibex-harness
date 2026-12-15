"""Unit and HTTP tests for authenticated management rate limiting."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from authclient.permissions import ADMIN, ORG_SETTINGS_WRITE
from prometheus_client import REGISTRY

from app.auth.client import StaticTokenValidator, ValidateResult
from app.errors import ApiError, RateLimitError
from app.rate_limit import (
    RateLimitDecision,
    RateLimitUnavailableError,
    UnavailableRateLimiter,
    management_bucket,
)
from app.rate_limit_enforcement import enforce_management_rate_limit
from app.session_stub import SESSION_KIND_ACCESS
from tests.unit.rate_limit_test_support import (
    BASE_MINUTE,
    PAT_A,
    PAT_A2,
    PAT_B,
    app_client,
    bearer_headers,
    manage_limiter,
    patch_org_session,
    session_token,
    validator_for,
)


def _metric_count(scope: str, outcome: str) -> float:
    return float(
        REGISTRY.get_sample_value(
            "ibex_api_rate_limit_decisions_total",
            {"scope": scope, "outcome": outcome},
        )
        or 0.0
    )



def test_management_bearer_threshold_retry_after_and_no_side_effects() -> None:
    org = uuid4()
    limiter = manage_limiter(limit=2)
    validator = validator_for(orgs={PAT_A: org})
    patcher, _session = patch_org_session(org)
    with app_client(limiter=limiter, validator=validator) as (app, client):
        app.state.api.session_factory = MagicMock()
        with patcher as session_with_org:
            one = client.get("/v1/tenant/ping", headers=bearer_headers())
            two = client.get("/v1/tenant/ping", headers=bearer_headers())
            assert one.status_code == 200 and two.status_code == 200
            assert session_with_org.call_count == 2
            inbound = "22222222-2222-4222-8222-222222222222"
            three = client.get(
                "/v1/tenant/ping",
                headers={**bearer_headers(), "X-Request-ID": inbound},
            )
            assert three.status_code == 429
            error = three.json()["error"]
            assert error["code"] == "RATE_LIMITED"
            assert error["message"] == "management API rate limit exceeded"
            assert three.headers["retry-after"] == "60"
            assert error["request_id"] == three.headers["x-request-id"] == inbound
            assert error["timestamp"]
            # The handler/session never ran for the rejected request.
            assert session_with_org.call_count == 2


def test_management_operator_session_threshold_and_handler_not_run() -> None:
    org = uuid4()
    limiter = manage_limiter(limit=1)
    token = session_token(SESSION_KIND_ACCESS, org)
    with app_client(limiter=limiter) as (_app, client):
        client.cookies.set("ibex_session", token)
        from app.routers import platform as platform_mod

        with (
            patch.object(
                platform_mod, "_postgres_status", AsyncMock(return_value="unavailable")
            ) as postgres,
            patch.object(platform_mod, "_auth_status", AsyncMock(return_value="unavailable")),
            patch.object(platform_mod, "_redis_status", AsyncMock(return_value="unavailable")),
        ):
            first = client.get("/v1/operator/platform/health")
            assert first.status_code == 200
            assert postgres.await_count == 1
            second = client.get("/v1/operator/platform/health")
            assert second.status_code == 429
            assert second.json()["error"]["code"] == "RATE_LIMITED"
            assert postgres.await_count == 1


def test_management_org_isolation_same_org_share_and_path_org_cannot_evade() -> None:
    org_a, org_b = uuid4(), uuid4()
    limiter = manage_limiter(limit=2)
    validator = validator_for(orgs={PAT_A: org_a, PAT_A2: org_a, PAT_B: org_b})
    patcher, _ = patch_org_session(org_a)
    with app_client(limiter=limiter, validator=validator) as (app, client):
        app.state.api.session_factory = MagicMock()
        with patcher:
            assert client.get("/v1/tenant/ping", headers=bearer_headers(PAT_A)).status_code == 200
            assert client.get("/v1/tenant/ping", headers=bearer_headers(PAT_A)).status_code == 200
            assert client.get("/v1/tenant/ping", headers=bearer_headers(PAT_A)).status_code == 429
            # A second token for the same org shares the org bucket.
            assert client.get("/v1/tenant/ping", headers=bearer_headers(PAT_A2)).status_code == 429
            # Org B is unaffected.
            assert client.get("/v1/tenant/ping", headers=bearer_headers(PAT_B)).status_code == 200
            # Org A exhausted: requesting path org B still charges token org A -> 429.
            path_b = f"/v1/organizations/{org_b}"
            assert client.get(path_b, headers=bearer_headers(PAT_A)).status_code == 429
            # Org B on its own path is not blocked by org A.
            from app.schemas.organizations import OrganizationResponse
            from tests.unit.org_user_test_support import sample_org_row

            org_b_response = OrganizationResponse.model_validate(sample_org_row(org_b))
            with patch(
                "app.routers.organizations.org_service.get_organization",
                AsyncMock(return_value=org_b_response),
            ):
                allowed_b = client.get(path_b, headers=bearer_headers(PAT_B))
            assert allowed_b.status_code == 200
            # Forwarding/org headers cannot switch the bucket or evade it.
            spoofed = client.get(
                "/v1/tenant/ping",
                headers={
                    **bearer_headers(PAT_A),
                    "X-Forwarded-For": "203.0.113.5",
                    "Forwarded": "for=203.0.113.6",
                    "X-Real-IP": "203.0.113.7",
                    "X-Org-Id": str(org_b),
                    "X-IBEX-Org-ID": str(org_b),
                },
            )
            assert spoofed.status_code == 429


def test_management_invalid_token_401_before_unavailable_limiter() -> None:
    validator = validator_for(orgs={PAT_A: uuid4()})
    with app_client(limiter=UnavailableRateLimiter(), validator=validator) as (_app, client):
        invalid = client.get("/v1/tenant/ping", headers=bearer_headers("bad-token"))
        assert invalid.status_code == 401
        assert invalid.json()["error"]["code"] == "INVALID_TOKEN"
        missing = client.get("/v1/tenant/ping")
        assert missing.status_code == 401
        assert missing.json()["error"]["code"] == "MISSING_TOKEN"
        valid = client.get("/v1/tenant/ping", headers=bearer_headers(PAT_A))
        assert valid.status_code == 503
        assert valid.json()["error"]["code"] == "SERVICE_DEGRADED"
        assert "retry-after" not in valid.headers


def test_management_invalid_operator_cookie_401_before_unavailable_limiter() -> None:
    with app_client(limiter=UnavailableRateLimiter()) as (_app, client):
        client.cookies.set("ibex_session", "a.b.c")
        response = client.get("/v1/operator/platform/health")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_management_unexpected_limiter_error_fails_closed_503(
    caplog: pytest.LogCaptureFixture,
) -> None:
    org = uuid4()
    validator = validator_for(orgs={PAT_A: org})
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=RuntimeError("management-boom"))
    limiter.aclose = AsyncMock()
    patcher, _session = patch_org_session(org)
    with (
        caplog.at_level(logging.ERROR),
        app_client(limiter=limiter, validator=validator) as (app, client),
    ):
        app.state.api.session_factory = MagicMock()
        with patcher as session_with_org:
            response = client.get("/v1/tenant/ping", headers=bearer_headers())
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert "retry-after" not in response.headers
    session_with_org.assert_not_called()
    assert "scope=management" in caplog.text
    assert "error_class=RuntimeError" in caplog.text
    assert "management-boom" not in caplog.text


def test_management_malformed_json_returns_validation_error_before_limiter() -> None:
    org = uuid4()
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=AssertionError("limiter must not run"))
    limiter.aclose = AsyncMock()
    validator = StaticTokenValidator(
        {
            PAT_A: ValidateResult(
                org_id=org,
                permissions=ADMIN | ORG_SETTINGS_WRITE,
                user_id="user-a",
            )
        }
    )
    with (
        app_client(limiter=limiter, validator=validator) as (app, client),
        patch("app.deps.session_with_org") as session_with_org,
    ):
        app.state.api.session_factory = MagicMock()
        response = client.patch(
            f"/v1/organizations/{org}",
            content=b'{"name": ',
            headers={**bearer_headers(), "Content-Type": "application/json"},
        )
    # The API maps RequestValidationError (including json_invalid) to 400
    # VALIDATION_ERROR; FastAPI's default is 422. The key invariant is that the
    # body parse fails before authentication/limiter/DB work runs.
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    limiter.check.assert_not_awaited()
    session_with_org.assert_not_called()


async def test_enforce_management_rate_limit_single_charge_marker() -> None:
    limiter = MagicMock()
    limiter.check = AsyncMock(
        return_value=RateLimitDecision(
            allowed=True,
            limit=10,
            remaining=9,
            retry_after_seconds=60,
            reset_unix=BASE_MINUTE + 60,
        )
    )
    request = SimpleNamespace(
        state=SimpleNamespace(),
        app=SimpleNamespace(
            state=SimpleNamespace(api=SimpleNamespace(rate_limiter=limiter))
        ),
    )
    org = uuid4()
    await enforce_management_rate_limit(request, org)
    await enforce_management_rate_limit(request, org)
    assert limiter.check.await_count == 1
    limiter.check.assert_awaited_once_with("management", management_bucket(org))
    assert request.state.ibex_management_rate_limit_charged is True


async def test_management_missing_or_unavailable_limiter_fails_closed_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    org = uuid4()
    request = SimpleNamespace(
        state=SimpleNamespace(),
        app=SimpleNamespace(state=SimpleNamespace(api=SimpleNamespace(rate_limiter=None))),
    )
    before = _metric_count("management", "error")
    with caplog.at_level(logging.ERROR), pytest.raises(ApiError) as missing:
        await enforce_management_rate_limit(request, org)
    assert missing.value.code == "SERVICE_DEGRADED"
    assert missing.value.message == "rate limit unavailable"
    assert _metric_count("management", "error") == before + 1
    assert "scope=management" in caplog.text
    assert "error_class=MissingLimiter" in caplog.text

    unavailable = MagicMock()
    unavailable.check = AsyncMock(side_effect=RateLimitUnavailableError("down"))
    request.app.state.api.rate_limiter = unavailable
    caplog.clear()
    with caplog.at_level(logging.ERROR), pytest.raises(ApiError) as error:
        await enforce_management_rate_limit(request, org)
    assert error.value.code == "SERVICE_DEGRADED"
    assert "error_class=RateLimitUnavailableError" in caplog.text
    assert str(org) not in caplog.text


async def test_management_rejected_logs_and_metrics_do_not_include_org_or_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    org = uuid4()
    decision = RateLimitDecision(
        allowed=False,
        limit=1,
        remaining=0,
        retry_after_seconds=12,
        reset_unix=BASE_MINUTE + 60,
    )
    limiter = MagicMock()
    limiter.check = AsyncMock(return_value=decision)
    request = SimpleNamespace(
        state=SimpleNamespace(),
        app=SimpleNamespace(state=SimpleNamespace(api=SimpleNamespace(rate_limiter=limiter))),
    )
    before_rejected = _metric_count("management", "rejected")
    before_allowed = _metric_count("management", "allowed")
    with caplog.at_level(logging.DEBUG), pytest.raises(RateLimitError) as rejected:
        await enforce_management_rate_limit(request, org)
    assert rejected.value.code == "RATE_LIMITED"
    assert rejected.value.retry_after_seconds == 12
    assert _metric_count("management", "rejected") == before_rejected + 1
    assert str(org) not in caplog.text
    assert "cookie" not in caplog.text.lower()
    assert "ibex_pat" not in caplog.text

    limiter.check = AsyncMock(
        return_value=RateLimitDecision(
            allowed=True,
            limit=2,
            remaining=1,
            retry_after_seconds=60,
            reset_unix=BASE_MINUTE + 60,
        )
    )
    await enforce_management_rate_limit(request, org)
    assert _metric_count("management", "allowed") == before_allowed + 1
