"""Session-route tests for management rate limiting."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from authclient.permissions import OPERATOR_METADATA_READ

from app.auth.session_refresh import RefreshedSession, ValidatedSession
from app.config import Settings
from app.session_stub import SESSION_KIND_ACCESS, SESSION_KIND_REFRESH
from tests.unit.rate_limit_test_support import (
    PAT_A,
    OverLimitSessionSpec,
    app_client,
    assert_rate_limited_429,
    bearer_headers,
    exhausted_org_limiter,
    manage_limiter,
    over_limit_session_client,
    rsa_keypair,
    rsa_signed_token,
    session_token,
    set_session_proof,
    staging_operator_settings,
    validator_for,
)

_STAGING_ORIGIN = "https://operator.ibexharness.com"


def _forbidden_limiter() -> MagicMock:
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=AssertionError("limiter must not run"))
    limiter.aclose = AsyncMock()
    return limiter


def test_management_me_cookie_and_bearer_share_org_bucket() -> None:
    org = uuid4()
    limiter = manage_limiter(limit=2)
    validator = validator_for(orgs={PAT_A: org})
    with app_client(limiter=limiter, validator=validator) as (_app, client):
        client.cookies.set("ibex_session", session_token(SESSION_KIND_ACCESS, org))
        allowed = client.get("/v1/operator/session/me")
        assert allowed.status_code == 200
        assert allowed.json()["auth"] == "cookie"
        # Clear the session cookie so the second call exercises the bearer
        # fallback branch and still shares the same org bucket.
        client.cookies.clear()
        bearer_allowed = client.get("/v1/operator/session/me", headers=bearer_headers(PAT_A))
        assert bearer_allowed.status_code == 200
        assert bearer_allowed.json()["auth"] == "bearer"
        rejected = client.get("/v1/operator/session/me", headers=bearer_headers(PAT_A))
        assert_rate_limited_429(rejected)


def test_management_me_non_development_remote_cookie_over_limit() -> None:
    org = uuid4()
    validated = ValidatedSession(
        subject="user-1",
        org_id=str(org),
        permissions=OPERATOR_METADATA_READ,
        session_id="sid-1",
        jti="jti-1",
    )
    settings = staging_operator_settings("configured-public-key")
    with (
        app_client(settings=settings, limiter=exhausted_org_limiter(org)) as (_app, client),
        patch(
            "app.routers.session.validate_operator_session",
            new=AsyncMock(return_value=validated),
        ) as validate,
    ):
        client.cookies.set("ibex_session", "opaque-auth-owned-token")
        response = client.get("/v1/operator/session/me")
    assert_rate_limited_429(response)
    validate.assert_awaited_once()


def test_management_me_non_development_invalid_org_claim_401() -> None:
    invalid_session = ValidatedSession(
        subject="user-1",
        org_id="not-a-uuid",
        permissions=OPERATOR_METADATA_READ,
        session_id="sid-1",
        jti="jti-1",
    )
    limiter = _forbidden_limiter()
    settings = staging_operator_settings("configured-public-key")
    with (
        app_client(settings=settings, limiter=limiter) as (_app, client),
        patch(
            "app.routers.session.validate_operator_session",
            new=AsyncMock(return_value=invalid_session),
        ),
    ):
        client.cookies.set("ibex_session", "opaque-auth-owned-token")
        response = client.get("/v1/operator/session/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    limiter.check.assert_not_awaited()


def test_management_me_development_invalid_org_claim_401() -> None:
    limiter = _forbidden_limiter()
    claims = SimpleNamespace(org_id="not-a-uuid", sub="user-1", verify_method="HS256")
    with (
        app_client(limiter=limiter) as (_app, client),
        patch("app.routers.session.verify_token_opts", return_value=claims),
    ):
        client.cookies.set("ibex_session", "opaque-token")
        response = client.get("/v1/operator/session/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    limiter.check.assert_not_awaited()


def _session_proof_inputs(
    *, use_rs256: bool, kind: str, org: UUID
) -> tuple[str, Settings | None, str | None]:
    if not use_rs256:
        return session_token(kind, org), None, None
    key, pub_pem = rsa_keypair()
    return rsa_signed_token(key, org=org, kind=kind), staging_operator_settings(pub_pem), _STAGING_ORIGIN


def test_management_refresh_nondev_key_id_mismatch_fails_closed_503() -> None:
    key, pub_pem = rsa_keypair()
    org = uuid4()
    settings = staging_operator_settings(pub_pem)
    with (
        app_client(settings=settings, limiter=manage_limiter(limit=10)) as (_app, client),
        patch("app.routers.session.refresh_operator_session", new=AsyncMock()) as refresh_fn,
    ):
        headers = set_session_proof(
            client,
            cookie_name="ibex_refresh",
            token=rsa_signed_token(key, org=org, kind="refresh", kid="other-kid"),
            origin=_STAGING_ORIGIN,
        )
        response = client.post("/v1/operator/session/refresh", headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    assert response.json()["error"]["message"] == "session verification key mismatch"
    assert "set-cookie" not in response.headers
    refresh_fn.assert_not_awaited()


def test_management_refresh_malformed_passes_through_without_bucket_charge() -> None:
    rs256_pem = (
        "-----BEGIN PUBLIC KEY-----\n"
        "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA\n"
        "-----END PUBLIC KEY-----"
    )
    limiter = MagicMock()
    limiter.check = AsyncMock(side_effect=AssertionError("malformed token must not charge"))
    limiter.aclose = AsyncMock()
    settings = staging_operator_settings(rs256_pem)
    with (
        app_client(settings=settings, limiter=limiter) as (_app, client),
        patch(
            "app.routers.session.refresh_operator_session",
            new=AsyncMock(return_value=RefreshedSession("new-access", "new-refresh")),
        ) as refresh_fn,
    ):
        headers = set_session_proof(
            client,
            cookie_name="ibex_refresh",
            token="malformed-but-cookie-present",
            origin=_STAGING_ORIGIN,
        )
        response = client.post("/v1/operator/session/refresh", headers=headers)
    assert response.status_code == 200
    assert response.json()["provisional"] is False
    refresh_fn.assert_awaited_once()
    limiter.check.assert_not_awaited()


def test_management_logout_dev_missing_or_invalid_cookie_still_clears() -> None:
    with app_client(limiter=manage_limiter(limit=1)) as (_app, client):
        missing = client.post("/v1/operator/session/logout")
        assert missing.status_code == 200
        assert missing.json() == {"status": "ok"}
        assert any(
            header.startswith("ibex_session=")
            for header in missing.headers.get_list("set-cookie")
        )
        headers = set_session_proof(
            client, cookie_name="ibex_session", token="not-a-valid-token"
        )
        invalid = client.post("/v1/operator/session/logout", headers=headers)
    assert invalid.status_code == 200
    assert any(
        header.startswith("ibex_session=")
        for header in invalid.headers.get_list("set-cookie")
    )


@pytest.mark.parametrize(
    ("action", "use_rs256", "cookie_name", "kind"),
    [
        ("refresh", False, "ibex_refresh", SESSION_KIND_REFRESH),
        ("refresh", True, "ibex_refresh", SESSION_KIND_REFRESH),
        ("logout", False, "ibex_session", SESSION_KIND_ACCESS),
        ("logout", True, "ibex_session", SESSION_KIND_ACCESS),
    ],
)
def test_management_session_route_over_limit_no_side_effects(
    action: str, use_rs256: bool, cookie_name: str, kind: str
) -> None:
    org = uuid4()
    token, settings, origin = _session_proof_inputs(
        use_rs256=use_rs256, kind=kind, org=org
    )
    spec = OverLimitSessionSpec(
        cookie_name=cookie_name, token=token, settings=settings, origin=origin
    )
    with (
        over_limit_session_client(org, spec) as (client, headers),
        patch("app.routers.session.issue_token_opts") as issue,
        patch("app.routers.session.refresh_operator_session", new=AsyncMock()) as refresh_fn,
        patch("app.routers.session.revoke_operator_session", new=AsyncMock()) as revoke,
        patch("app.routers.session._clear_session_cookies") as clear,
    ):
        response = client.post(f"/v1/operator/session/{action}", headers=headers)
    assert_rate_limited_429(response)
    if action == "refresh":
        issue.assert_not_called()
        refresh_fn.assert_not_awaited()
    else:
        revoke.assert_not_awaited()
        clear.assert_not_called()


def test_management_csrf_403_precedes_limiter_on_cookie_mutation() -> None:
    org = uuid4()
    with app_client(limiter=exhausted_org_limiter(org)) as (_app, client):
        client.cookies.set("ibex_session", session_token(SESSION_KIND_ACCESS, org))
        client.cookies.set("ibex_csrf", "cookie-token")
        response = client.post("/v1/operator/session/logout")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
