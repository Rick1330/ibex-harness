"""Operator session gate and cookie-security probes."""

from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.requests import Request

from app.config import Settings
from app.errors import ApiError
from app.routers.session import _cookie_security, require_session_me


def _gate_settings(**fields: object) -> Settings:
    """Build a Settings without validation, forwarding exactly the fields given."""
    return Settings.model_construct(**fields)


def _require_me_request(settings: Settings, path: str = "/") -> Request:
    app = Starlette()
    app.state.settings = settings
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 123),
            "server": ("test", 80),
            "app": app,
        }
    )


def test_me_non_development_without_public_keys_fails_degraded() -> None:
    settings = _gate_settings(
        environment="staging",
        operator_feature_enabled=True,
        jwt_public_keys_pem=None,
        dashboard_session_cookie_name="ibex_session",
    )
    request = _require_me_request(settings, "/v1/operator/session/me")
    with pytest.raises(ApiError) as exc:
        require_session_me(request)
    assert exc.value.code == "SERVICE_DEGRADED"
    assert exc.value.detail == "set DASHBOARD_JWT_PUBLIC_KEYS_PEM"


def test_require_me_verify_material_dev_missing_both_secrets() -> None:
    settings = _gate_settings(
        environment="development",
        operator_feature_enabled=True,
        jwt_hmac_secret=None,
        jwt_public_keys_pem=None,
        dashboard_session_cookie_name="ibex_session",
    )
    request = _require_me_request(settings)
    with pytest.raises(ApiError) as exc:
        require_session_me(request)
    assert exc.value.code == "SERVICE_DEGRADED"
    assert "JWT_HMAC_SECRET" in (exc.value.detail or "")


def test_cookie_security_samesite_none_forces_secure() -> None:
    settings = _gate_settings(cookie_samesite="none", cookie_secure=False)
    secure, samesite = _cookie_security(settings)
    assert secure is True
    assert samesite == "none"
