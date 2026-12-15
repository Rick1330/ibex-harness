"""Session-route tests for management rate limiting."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from authclient.permissions import OPERATOR_METADATA_READ

from app.auth.session_refresh import RefreshedSession, ValidatedSession
from app.config import Settings
from app.rate_limit import UnavailableRateLimiter
from app.session_stub import SESSION_KIND_ACCESS, SESSION_KIND_REFRESH
from tests.unit.operator.conftest import operator_settings
from tests.unit.rate_limit_test_support import (
    PAT_A,
    OverLimitSessionSpec,
    RsaTokenSpec,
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


def _spy_limiter(limiter: object) -> MagicMock:
    spy = MagicMock()
    spy.check = AsyncMock(wraps=limiter.check)
    spy.aclose = AsyncMock()
    return spy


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
    token = rsa_signed_token(key, RsaTokenSpec(org=org, kind=kind))
    return token, staging_operator_settings(pub_pem), _STAGING_ORIGIN


@dataclass(frozen=True, slots=True)
class _RefreshFailure:
    status: int
    code: str
    message: str | None = None


def _assert_refresh_rejected(
    settings: Settings,
    token: str,
    expected: _RefreshFailure,
    limiter: object | None = None,
) -> None:
    actual_limiter = limiter if limiter is not None else _forbidden_limiter()
    with (
        app_client(settings=settings, limiter=actual_limiter) as (_, client),
        patch(
            "app.routers.session.refresh_operator_session",
            new=AsyncMock(return_value=RefreshedSession("new-access", "new-refresh")),
        ) as refresh_fn,
    ):
        headers = set_session_proof(
            client, cookie_name="ibex_refresh", token=token, origin=_STAGING_ORIGIN
        )
        response = client.post("/v1/operator/session/refresh", headers=headers)
    assert response.status_code == expected.status
    error = response.json()["error"]
    assert error["code"] == expected.code
    if expected.message is not None:
        assert error["message"] == expected.message
    assert "set-cookie" not in response.headers
    refresh_fn.assert_not_awaited()
    actual_limiter.check.assert_not_awaited()


@pytest.mark.parametrize("limiter_kind", ["exhausted", "unavailable"])
def test_management_refresh_same_kid_key_set_drift_fails_closed(
    limiter_kind: str,
) -> None:
    _, pub_pem = rsa_keypair()
    drifted_key, _ = rsa_keypair()
    org = uuid4()
    base = (
        exhausted_org_limiter(org)
        if limiter_kind == "exhausted"
        else UnavailableRateLimiter()
    )
    token = rsa_signed_token(
        drifted_key, RsaTokenSpec(org=org, kind="refresh", kid="v1")
    )
    _assert_refresh_rejected(
        staging_operator_settings(pub_pem),
        token,
        _RefreshFailure(401, "INVALID_TOKEN"),
        _spy_limiter(base),
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _raw_alg_token(alg: str, org: UUID) -> str:
    now = int(time.time())
    header = _b64(json.dumps({"alg": alg, "typ": "JWT", "kid": "v1"}).encode())
    payload = _b64(
        json.dumps(
            {
                "iss": "ibex-harness",
                "aud": "ibex-dashboard",
                "sub": "user-1",
                "org_id": str(org),
                "permissions": OPERATOR_METADATA_READ,
                "session_kind": "refresh",
                "iat": now - 1,
                "exp": now + 300,
                "jti": "jti-test",
                "sid": "sid-test",
                "fid": "fid-test",
            }
        ).encode()
    )
    return f"{header}.{payload}.sig"


def _invalid_refresh_token(failure: str, key, org: UUID) -> str:
    specs = {
        "wrong_issuer": RsaTokenSpec(org=org, kind="refresh", issuer="other-issuer"),
        "wrong_audience": RsaTokenSpec(org=org, kind="refresh", audience="other-audience"),
        "wrong_kind": RsaTokenSpec(org=org, kind="access"),
        "expired": RsaTokenSpec(org=org, kind="refresh", expires_in=-10),
    }
    if failure in specs:
        return rsa_signed_token(key, specs[failure])
    if failure == "bad_payload_utf8":
        header = _b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "v1"}).encode())
        return f"{header}.{_b64(bytes([0xFF]))}.sig"
    alg = "none" if failure == "unsupported_alg" else "HS256"
    return _raw_alg_token(alg, org)


def _rejection_case(case: str) -> tuple[Settings, str, _RefreshFailure]:
    org = uuid4()
    invalid = _RefreshFailure(401, "INVALID_TOKEN")
    if case == "missing_public_keys":
        settings = operator_settings(
            database_url=None, jwt_hmac_secret=None, jwt_public_keys_pem=None
        )
        return settings, _raw_alg_token("RS256", org), _RefreshFailure(
            503, "SERVICE_DEGRADED", "session public keys not configured"
        )
    if case in {"malformed", "bad_header_utf8"}:
        token = "malformed-but-cookie-present" if case == "malformed" else "gA.e30.sig"
        return staging_operator_settings("configured-public-key"), token, invalid
    key, pub_pem = rsa_keypair()
    if case == "malformed_public_keys":
        token = rsa_signed_token(key, RsaTokenSpec(org=org, kind="refresh"))
        return (
            staging_operator_settings("not-a-valid-pem"),
            token,
            _RefreshFailure(503, "SERVICE_DEGRADED", "session public keys not configured"),
        )
    if case == "key_id_mismatch":
        token = rsa_signed_token(
            key, RsaTokenSpec(org=org, kind="refresh", kid="other-kid")
        )
        return (
            staging_operator_settings(pub_pem),
            token,
            _RefreshFailure(503, "SERVICE_DEGRADED", "session verification key mismatch"),
        )
    return (
        staging_operator_settings(pub_pem),
        _invalid_refresh_token(case, key, org),
        invalid,
    )


@pytest.mark.parametrize(
    "case",
    [
        "key_id_mismatch",
        "malformed",
        "bad_header_utf8",
        "wrong_issuer",
        "wrong_audience",
        "wrong_kind",
        "expired",
        "unsupported_alg",
        "hs256_outside_dev",
        "bad_payload_utf8",
        "missing_public_keys",
        "malformed_public_keys",
    ],
)
def test_management_refresh_rejections_fail_closed(case: str) -> None:
    settings, token, expected = _rejection_case(case)
    _assert_refresh_rejected(settings, token, expected)


def test_management_refresh_valid_token_charges_org_before_rotation() -> None:
    key, pub_pem = rsa_keypair()
    org = uuid4()
    token = rsa_signed_token(key, RsaTokenSpec(org=org, kind="refresh"))
    with (
        app_client(
            settings=staging_operator_settings(pub_pem),
            limiter=manage_limiter(limit=1),
        ) as (_, client),
        patch(
            "app.routers.session.refresh_operator_session",
            new=AsyncMock(return_value=RefreshedSession("access", "refresh")),
        ) as refresh_fn,
    ):
        headers = set_session_proof(
            client,
            cookie_name="ibex_refresh",
            token=token,
            origin=_STAGING_ORIGIN,
        )
        ok = client.post("/v1/operator/session/refresh", headers=headers)
        assert ok.status_code == 200
        assert "set-cookie" in ok.headers
        headers = set_session_proof(
            client,
            cookie_name="ibex_refresh",
            token=token,
            origin=_STAGING_ORIGIN,
        )
        rejected = client.post("/v1/operator/session/refresh", headers=headers)
    assert_rate_limited_429(rejected)
    refresh_fn.assert_awaited_once()
    assert refresh_fn.await_args.kwargs["refresh_token"] == token


def test_management_refresh_missing_cookie_401_before_limiter_or_auth() -> None:
    limiter = _forbidden_limiter()
    with (
        app_client(
            settings=staging_operator_settings("configured-public-key"),
            limiter=limiter,
        ) as (_, client),
        patch("app.routers.session.refresh_operator_session", new=AsyncMock()) as refresh_fn,
    ):
        response = client.post(
            "/v1/operator/session/refresh", headers={"Origin": _STAGING_ORIGIN}
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    assert "set-cookie" not in response.headers
    refresh_fn.assert_not_awaited()
    limiter.check.assert_not_awaited()


def test_management_refresh_csrf_failure_precedes_limiter_and_rotation() -> None:
    key, pub_pem = rsa_keypair()
    org = uuid4()
    limiter = _forbidden_limiter()
    with (
        app_client(settings=staging_operator_settings(pub_pem), limiter=limiter) as (
            _,
            client,
        ),
        patch("app.routers.session.refresh_operator_session", new=AsyncMock()) as refresh_fn,
    ):
        client.cookies.set(
            "ibex_refresh", rsa_signed_token(key, RsaTokenSpec(org=org, kind="refresh"))
        )
        response = client.post(
            "/v1/operator/session/refresh", headers={"Origin": _STAGING_ORIGIN}
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    refresh_fn.assert_not_awaited()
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
