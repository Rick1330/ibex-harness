"""Session-bound step-up issuance route: POST /v1/auth/step-up/session."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Self
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from apierror_py import (
    INSUFFICIENT_PERMISSIONS,
    INVALID_REQUEST,
    INVALID_TOKEN,
    PERMISSION_ELEVATION_DENIED,
    RATE_LIMITED,
    SERVICE_DEGRADED,
    VALIDATION_ERROR,
)
from authclient.permissions import OPERATOR_METADATA_READ, ORG_SETTINGS_WRITE
from fastapi.testclient import TestClient

from app.auth.client import (
    AuthFailedError,
    AuthUnavailableError,
    StaticTokenValidator,
    ValidateResult,
)
from app.auth.session_refresh import (
    CreateSessionStepUpParams,
    IssuedStepUp,
    RefreshedSession,
    StepUpAttemptLimitError,
    StepUpTOTPUnavailableError,
    ValidatedSession,
)
from app.routers.step_up import _BEARER_STEP_UP_ACTIONS, _SESSION_STEP_UP_ACTIONS
from tests.unit.operator.conftest import create_operator_app, login_with_csrf, operator_settings

PAT = "ibex_pat_session_step_up"
EXPIRES_AT = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PUBLIC_KEY_PEM = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA\n"
    "-----END PUBLIC KEY-----"
)
ORIGIN = "http://localhost:3100"


class _RoleResult:
    def __init__(self, role: object) -> None:
        self._role = role

    def scalar_one_or_none(self) -> object:
        return self._role


class _RoleSession:
    def __init__(self, role: object) -> None:
        self.role = role
        self.queries: list[tuple[str, dict[str, object]]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute(self, statement: object, params: dict[str, object]) -> _RoleResult:
        self.queries.append((str(statement), dict(params)))
        return _RoleResult(self.role)


def _patch_role(monkeypatch: pytest.MonkeyPatch, role: object) -> _RoleSession:
    role_session = _RoleSession(role)

    def _session_with_org(_factory: object, _org_id: str) -> _RoleSession:
        return role_session

    monkeypatch.setattr("app.authz.session_with_org", _session_with_org)
    return role_session


def _client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    role: object = "admin",
    permissions: int = ORG_SETTINGS_WRITE,
    org_id: UUID | None = None,
):
    org = org_id or uuid4()
    validator = StaticTokenValidator(
        {PAT: ValidateResult(org_id=org, permissions=permissions, user_id="user-1")}
    )
    settings = operator_settings(
        environment="staging",
        jwt_hmac_secret=None,
        jwt_public_keys_pem=PUBLIC_KEY_PEM,
        redis_url="redis://127.0.0.1:6379/0",
        cookie_secure=True,
    )
    cm = create_operator_app(settings=settings, validator=validator)
    app, client = cm.__enter__()
    _patch_role(monkeypatch, role)
    monkeypatch.setattr(
        "app.routers.session.issue_operator_session",
        AsyncMock(
            return_value=RefreshedSession(
                access_token="opaque-access", refresh_token="opaque-refresh"
            )
        ),
    )
    monkeypatch.setattr(
        "app.operator_session_auth.validate_operator_session",
        AsyncMock(
            return_value=ValidatedSession(
                subject="user-1",
                org_id=str(org),
                permissions=permissions,
                session_id="sid-1",
                jti="jti-1",
            )
        ),
    )
    return cm, app, client, org


def _close(cm: Any) -> None:
    cm.__exit__(None, None, None)


def _login(client: TestClient) -> str:
    """Log in via AuthService double; copy secure cookies into the test jar.

    Non-development cookies are Secure, so httpx will not replay them over the
    test client's http://testserver base URL. Set the same opaque values on the
    client jar without the Secure flag so the cookie-session route sees them.
    """
    csrf = login_with_csrf(client, pat=PAT)
    client.cookies.clear()
    client.cookies.set("ibex_session", "opaque-access")
    client.cookies.set("ibex_refresh", "opaque-refresh")
    client.cookies.set("ibex_csrf", csrf)
    return csrf


def _post(
    client: TestClient,
    csrf: str | None,
    *,
    action: str = "operator.agent.pause",
    code: str = "654321",
):
    headers = {"Origin": ORIGIN}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    return client.post(
        "/v1/auth/step-up/session",
        json={"action": action, "code": code},
        headers=headers,
    )


def test_action_registries_are_split_per_issuance_route() -> None:
    assert set(_BEARER_STEP_UP_ACTIONS) == {"org.delete"}
    assert _BEARER_STEP_UP_ACTIONS["org.delete"] == ORG_SETTINGS_WRITE
    expected = {
        "operator.agent.activate",
        "operator.agent.pause",
        "operator.agent.archive",
    }
    assert set(_SESSION_STEP_UP_ACTIONS) == expected
    for action in expected:
        assert _SESSION_STEP_UP_ACTIONS[action] == ORG_SETTINGS_WRITE


def test_session_step_up_issues_bound_proof_for_verified_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rpc = AsyncMock(return_value=IssuedStepUp(token="session-proof", expires_at=EXPIRES_AT))
    cm, app, client, org = _client(monkeypatch)
    try:
        csrf = _login(client)
        access_cookie = client.cookies.get(app.state.settings.dashboard_session_cookie_name)
        with patch("app.routers.step_up.create_session_step_up", new=rpc):
            resp = _post(client, csrf)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["token"] == "session-proof"
        assert body["expires_at"].startswith("2026-01-01T12:00:00")
        assert resp.headers["cache-control"] == "no-store"
        args, kwargs = rpc.await_args
        params = args[1]
        assert isinstance(params, CreateSessionStepUpParams)
        assert params.action == "operator.agent.pause"
        assert params.code == "654321"
        assert kwargs["access_token"] == access_cookie
        assert kwargs["org_id"] == str(org)
    finally:
        _close(cm)


def test_session_step_up_missing_session_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    rpc = AsyncMock(return_value=IssuedStepUp(token="session-proof", expires_at=EXPIRES_AT))
    cm, _app, client, _org = _client(monkeypatch)
    try:
        with patch("app.routers.step_up.create_session_step_up", new=rpc):
            resp = client.post(
                "/v1/auth/step-up/session",
                json={"action": "operator.agent.pause", "code": "654321"},
            )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == INVALID_TOKEN
        rpc.assert_not_awaited()
    finally:
        _close(cm)


@pytest.mark.parametrize(
    ("role", "permissions", "message"),
    [
        ("member", ORG_SETTINGS_WRITE, "Insufficient role"),
        ("viewer", ORG_SETTINGS_WRITE, "Insufficient role"),
        (None, ORG_SETTINGS_WRITE, "Insufficient role"),
        ("owner", OPERATOR_METADATA_READ, "Insufficient permissions"),
    ],
    ids=["member", "viewer", "missing-user", "missing-org-settings-write"],
)
def test_session_step_up_requires_owner_or_admin_and_org_settings_write(
    monkeypatch: pytest.MonkeyPatch,
    role: object,
    permissions: int,
    message: str,
) -> None:
    rpc = AsyncMock(return_value=IssuedStepUp(token="session-proof", expires_at=EXPIRES_AT))
    cm, _app, client, _org = _client(monkeypatch, role=role, permissions=permissions)
    try:
        csrf = _login(client)
        with patch("app.routers.step_up.create_session_step_up", new=rpc):
            resp = _post(client, csrf)
        assert resp.status_code == 403
        error = resp.json()["error"]
        assert error["code"] == INSUFFICIENT_PERMISSIONS
        assert error["message"] == message
        rpc.assert_not_awaited()
    finally:
        _close(cm)


@dataclass(frozen=True)
class _InvalidStepUpCase:
    action: str
    code: str
    send_csrf: bool
    status_code: int
    error_code: str


_INVALID_STEP_UP_CASES = (
    pytest.param(
        _InvalidStepUpCase("org.suspend", "654321", True, 400, INVALID_REQUEST),
        id="unknown-action",
    ),
    pytest.param(
        _InvalidStepUpCase("org.delete", "654321", True, 400, INVALID_REQUEST),
        id="bearer-only-org-delete",
    ),
    pytest.param(
        _InvalidStepUpCase(
            "operator.agent.pause", "12", True, 400, VALIDATION_ERROR
        ),
        id="malformed-code",
    ),
    pytest.param(
        _InvalidStepUpCase(
            "operator.agent.pause", "654321", False, 403, "csrf_failed"
        ),
        id="missing-csrf",
    ),
)


@pytest.mark.parametrize("case", _INVALID_STEP_UP_CASES)
def test_session_step_up_rejects_invalid_request_or_csrf(
    monkeypatch: pytest.MonkeyPatch,
    case: _InvalidStepUpCase,
) -> None:
    rpc = AsyncMock(return_value=IssuedStepUp(token="session-proof", expires_at=EXPIRES_AT))
    cm, _app, client, _org = _client(monkeypatch)
    try:
        csrf = _login(client)
        with patch("app.routers.step_up.create_session_step_up", new=rpc):
            resp = _post(
                client,
                csrf if case.send_csrf else None,
                action=case.action,
                code=case.code,
            )
        assert resp.status_code == case.status_code
        assert resp.json()["error"]["code"] == case.error_code
        rpc.assert_not_awaited()
    finally:
        _close(cm)


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (AuthFailedError("refused"), 403, PERMISSION_ELEVATION_DENIED),
        (StepUpTOTPUnavailableError("totp not configured"), 403, PERMISSION_ELEVATION_DENIED),
        (StepUpTOTPUnavailableError("totp not enrolled"), 403, PERMISSION_ELEVATION_DENIED),
        (StepUpAttemptLimitError("attempt limit"), 429, RATE_LIMITED),
        (AuthUnavailableError("session jwt issuer not configured"), 503, SERVICE_DEGRADED),
        (AuthUnavailableError("session lifecycle not configured"), 503, SERVICE_DEGRADED),
        # An AuthUnavailableError carrying the TOTP text is still an outage: the
        # route maps by exception class, never by message string.
        (AuthUnavailableError("totp not configured"), 503, SERVICE_DEGRADED),
        (AuthUnavailableError("auth unavailable"), 503, SERVICE_DEGRADED),
    ],
    ids=[
        "invalid-code",
        "totp-not-configured",
        "totp-not-enrolled",
        "attempt-limit",
        "session-issuer-missing",
        "session-lifecycle-missing",
        "unavailable-with-totp-text",
        "unavailable",
    ],
)
def test_session_step_up_maps_auth_failures(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    rpc = AsyncMock(side_effect=error)
    cm, _app, client, _org = _client(monkeypatch)
    try:
        csrf = _login(client)
        with patch("app.routers.step_up.create_session_step_up", new=rpc):
            resp = _post(client, csrf)
        assert resp.status_code == status_code
        assert resp.json()["error"]["code"] == code
        if status_code == 403:
            assert resp.json()["error"]["message"] == "invalid step-up code"
    finally:
        _close(cm)


def test_session_step_up_does_not_log_code_or_access_token(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rpc = AsyncMock(return_value=IssuedStepUp(token="session-proof", expires_at=EXPIRES_AT))
    cm, app, client, _org = _client(monkeypatch)
    try:
        csrf = _login(client)
        access_cookie = client.cookies.get(app.state.settings.dashboard_session_cookie_name)
        assert access_cookie
        with (
            caplog.at_level(logging.DEBUG),
            patch("app.routers.step_up.create_session_step_up", new=rpc),
        ):
            resp = _post(client, csrf, code="987654")
        assert resp.status_code == 200
        logged = " ".join(record.getMessage() for record in caplog.records)
        assert "987654" not in logged
        assert access_cookie not in logged
        assert "session-proof" not in logged
        assert access_cookie not in repr(
            CreateSessionStepUpParams(action="operator.agent.pause", code="987654")
        )
    finally:
        _close(cm)


def test_session_step_up_refuses_development_hmac_session_with_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rpc = AsyncMock(return_value=IssuedStepUp(token="session-proof", expires_at=EXPIRES_AT))
    org = uuid4()
    validator = StaticTokenValidator(
        {PAT: ValidateResult(org_id=org, permissions=ORG_SETTINGS_WRITE, user_id="user-1")}
    )
    cm = create_operator_app(settings=operator_settings(), validator=validator)
    _app, client = cm.__enter__()
    _patch_role(monkeypatch, "admin")
    try:
        csrf = login_with_csrf(client, pat=PAT)
        with patch("app.routers.step_up.create_session_step_up", new=rpc):
            resp = _post(client, csrf)
        assert resp.status_code == 503
        error = resp.json()["error"]
        assert error["code"] == SERVICE_DEGRADED
        assert error["message"] == (
            "session step-up issuance requires a non-development AuthService session"
        )
        rpc.assert_not_awaited()
    finally:
        _close(cm)
