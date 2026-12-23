from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from apierror_py import INVALID_TOKEN, SERVICE_DEGRADED
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request

from app.auth.client import AuthFailedError, AuthUnavailableError
from app.auth.session_refresh import ValidatedSession
from app.config import Settings
from app.errors import ApiError
from app.operator_session_auth import (
    OperatorSessionAuthorization,
    _verified_local_session,
    require_operator_session,
)
from app.rate_limit import InMemoryRateLimiter


def _request(settings: Settings, token: str | None = "opaque") -> Request:
    app = Starlette()
    app.state.settings = settings
    app.state.api = SimpleNamespace(rate_limiter=InMemoryRateLimiter())
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [] if token is None else [(b"cookie", f"ibex_session={token}".encode())],
        "client": ("127.0.0.1", 123),
        "server": ("test", 80),
        "app": app,
    }
    return Request(scope)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "development",
        "operator_feature_enabled": True,
        # model_construct skips validation, so the fixture supplies the field's
        # declared type: a plain str would reach secret_or_none un-wrapped.
        "jwt_hmac_secret": SecretStr("h" * 32),
        "auth_lifecycle_token": SecretStr("test-auth-lifecycle-token-0123456789abcdef0123"),
        "auth_issue_token": SecretStr("test-auth-issue-token-0123456789abcdef01234567"),
        "jwt_public_keys_pem": None,
        "jwt_issuer": "ibex-harness",
        "jwt_audience": "ibex-dashboard",
        "dashboard_session_cookie_name": "ibex_session",
        "auth_grpc_addr": "127.0.0.1:50051",
        "auth_timeout_ms": 100,
    }
    values.update(overrides)
    return Settings.model_construct(**values)


def test_local_operator_session_rejects_non_uuid_org_context() -> None:
    settings = _settings()
    claims = SimpleNamespace(org_id="not-a-uuid", permissions=0, session_id="sid")
    patched = patch("app.operator_session_auth.verify_token_opts", return_value=claims)
    patched.start()
    try:
        with pytest.raises(ApiError) as exc:
            _verified_local_session("token", settings)
    finally:
        patched.stop()
    assert exc.value.code == INVALID_TOKEN
    assert exc.value.message == "missing org context in session"


def test_authservice_operator_session_rejects_incomplete_verified_claims() -> None:
    settings = _settings(
        environment="staging",
        jwt_hmac_secret=None,
        jwt_public_keys_pem="configured-public-key",
    )
    incomplete = ValidatedSession(
        subject="", org_id=str(uuid4()), permissions=0, session_id="sid", jti="jti"
    )
    pending = require_operator_session(_request(settings))
    patched = patch("app.operator_session_auth.validate_operator_session", return_value=incomplete)
    validate = patched.start()
    try:
        with pytest.raises(ApiError) as exc:
            asyncio.run(pending)
    finally:
        patched.stop()
    assert exc.value.code == INVALID_TOKEN
    assert exc.value.message == "incomplete session claims"
    rpc = validate.await_args.args[0]
    assert isinstance(rpc.lifecycle_token, str)
    assert rpc.lifecycle_token == "test-auth-lifecycle-token-0123456789abcdef0123"


def test_local_operator_session_binds_verified_identity_to_request_state() -> None:
    settings = _settings()
    authorization = OperatorSessionAuthorization(
        org_id=uuid4(), permissions=7, session_id="sid", subject="user-1"
    )
    request = _request(settings)
    with patch(
        "app.operator_session_auth._verified_local_session",
        return_value=authorization,
    ):
        result = asyncio.run(require_operator_session(request))
    assert result is authorization
    assert request.state.ibex_session_org_id == str(authorization.org_id)
    assert request.state.ibex_session_sub == "user-1"
    assert request.state.ibex_session_id == "sid"


def test_local_operator_session_rejects_missing_subject() -> None:
    settings = _settings()
    request = _request(settings)
    authorization = OperatorSessionAuthorization(
        org_id=uuid4(), permissions=7, session_id="sid", subject=""
    )
    pending = require_operator_session(request)
    patched = patch("app.operator_session_auth._verified_local_session", return_value=authorization)
    patched.start()
    try:
        with pytest.raises(ApiError) as exc:
            asyncio.run(pending)
    finally:
        patched.stop()
    assert exc.value.code == INVALID_TOKEN
    assert exc.value.message == "missing session subject"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"operator_feature_enabled": False}, "operator feature disabled"),
        (
            {"jwt_hmac_secret": None, "jwt_public_keys_pem": None},
            "session verification key not configured",
        ),
    ],
)
def test_operator_session_rejects_unavailable_local_configuration(
    overrides: dict[str, object], message: str
) -> None:
    request = _request(_settings(**overrides))
    pending = require_operator_session(request)
    with pytest.raises(ApiError, match=message):
        asyncio.run(pending)


def test_operator_session_rejects_missing_cookie() -> None:
    pending = require_operator_session(_request(_settings(), token=None))
    with pytest.raises(ApiError, match="missing session cookie"):
        asyncio.run(pending)


def test_local_operator_session_rejects_token_verification_error() -> None:
    from app.session_stub import SessionStubError

    patched = patch(
        "app.operator_session_auth.verify_token_opts",
        side_effect=SessionStubError("expired"),
    )
    settings = _settings()
    patched.start()
    try:
        with pytest.raises(ApiError, match="expired"):
            _verified_local_session("token", settings)
    finally:
        patched.stop()


def test_local_operator_session_rejects_missing_org_claim() -> None:
    claims = SimpleNamespace(org_id=None, permissions=0, session_id="sid", sub="user")
    patched = patch("app.operator_session_auth.verify_token_opts", return_value=claims)
    settings = _settings()
    patched.start()
    try:
        with pytest.raises(ApiError, match="missing org context"):
            _verified_local_session("token", settings)
    finally:
        patched.stop()


def test_local_operator_session_builds_authorization() -> None:
    org = uuid4()
    claims = SimpleNamespace(org_id=org, permissions=7, session_id="sid", sub="user")
    with patch("app.operator_session_auth.verify_token_opts", return_value=claims):
        result = _verified_local_session("token", _settings())
    assert result.org_id == org
    assert result.permissions == 7
    assert result.session_id == "sid"
    assert result.subject == "user"


@pytest.mark.parametrize(
    ("error", "expected_code"),
    [
        (AuthFailedError("invalid"), INVALID_TOKEN),
        (ValueError("bad target"), SERVICE_DEGRADED),
        (AuthUnavailableError("down"), SERVICE_DEGRADED),
    ],
)
def test_remote_operator_session_maps_auth_errors(error: Exception, expected_code: str) -> None:
    settings = _settings(environment="staging", jwt_hmac_secret=None, jwt_public_keys_pem="public")
    pending = require_operator_session(_request(settings))
    patched = patch("app.operator_session_auth.validate_operator_session", side_effect=error)
    patched.start()
    try:
        with pytest.raises(ApiError) as exc:
            asyncio.run(pending)
    finally:
        patched.stop()
    assert exc.value.code == expected_code


def test_validated_session_claims_build_authorization() -> None:
    from app.operator_session_auth import _authorization_from_validated

    claims = ValidatedSession(
        subject="user-1", org_id=str(uuid4()), permissions=7, session_id="sid", jti="jti"
    )
    result = _authorization_from_validated(claims)
    assert result.subject == "user-1"
    assert result.session_id == "sid"


@pytest.mark.parametrize("missing", ["session_id", "jti"])
def test_validated_session_claims_require_all_identifiers(missing: str) -> None:
    from app.operator_session_auth import _require_complete_session_claims

    values = {"subject": "user", "session_id": "sid", "jti": "jti"}
    values[missing] = ""
    claims = ValidatedSession(org_id=str(uuid4()), permissions=0, **values)
    with pytest.raises(ApiError, match="incomplete session claims"):
        _require_complete_session_claims(claims)


def test_validated_session_claims_reject_invalid_org_id() -> None:
    from app.operator_session_auth import _authorization_from_validated

    claims = ValidatedSession(
        subject="user", org_id="not-a-uuid", permissions=0, session_id="sid", jti="jti"
    )
    with pytest.raises(ApiError, match="missing org context"):
        _authorization_from_validated(claims)
