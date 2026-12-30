"""Shared fixtures for 4.P.0 operator topology unit tests."""

from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from authclient.permissions import OPERATOR_METADATA_READ, ORG_SETTINGS_WRITE
from fastapi.testclient import TestClient

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings, secret_or_none
from app.main import ApiRuntimeOverrides, create_app
from app.rate_limit import InMemoryRateLimiter
from app.session_stub import (
    SESSION_KIND_ACCESS,
    SESSION_KIND_STEP_UP,
    TokenIssueOpts,
    TokenVerifyOpts,
    issue_token_opts,
    verify_token_opts,
)

HMAC_SECRET = "test-hmac-secret-for-4p0-32b-min!!"
CSRF_SECRET = "test-csrf-secret-for-4p0-32b-min!!"


def operator_settings(**kwargs: object) -> Settings:
    base: dict[str, object] = {
        "database_url": "postgresql+asyncpg://ibex:ibex@127.0.0.1:5432/ibex",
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
        # Present so any test that switches to a protected profile satisfies
        # the ADR-0097 §4 client CA requirement; the file is never read here.
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
    }
    base.update(kwargs)
    return Settings(**base)  # type: ignore[arg-type]


def login_probe_result(
    current: str = "ibex_runtime",
    session: str | None = None,
    *,
    current_super: bool = False,
    session_super: bool = False,
) -> MagicMock:
    """Result double whose ``.one()`` is the startup capability-login row."""
    result = MagicMock()
    result.one.return_value = (current, session or current, current_super, session_super)
    return result


def mock_engine() -> MagicMock:
    engine = MagicMock()
    engine.dispose = AsyncMock()
    conn = MagicMock()
    conn.execute = AsyncMock(return_value=login_probe_result())
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=None)
    engine.connect = MagicMock(return_value=conn)
    return engine


@pytest.fixture
def settings() -> Settings:
    return operator_settings()


@pytest.fixture
def validator() -> StaticTokenValidator:
    return StaticTokenValidator(
        {
            "ibex_pat_test_secret": ValidateResult(
                org_id=uuid4(), permissions=OPERATOR_METADATA_READ, user_id="u1"
            )
        }
    )


@pytest.fixture
def app_client(settings: Settings, validator: StaticTokenValidator):
    engine = mock_engine()
    with (
        patch("app.main.create_engine", return_value=engine),
        patch("app.main.create_session_factory", return_value=MagicMock()),
        patch("authclient.revoke.GRPCTokenRevoker") as revoker_cls,
        patch("authclient.tokens.GRPCTokenManager") as manager_cls,
        patch("authclient.provider_credentials.GRPCProviderCredentialManager") as cred_cls,
    ):
        for cls in (revoker_cls, manager_cls, cred_cls):
            inst = MagicMock()
            inst.aclose = AsyncMock()
            cls.return_value = inst
        app = create_app(
            settings=settings,
            validator=validator,
            runtime=ApiRuntimeOverrides(rate_limiter=InMemoryRateLimiter()),
        )
        client = TestClient(app)
        client.__enter__()
        try:
            yield app, client
        finally:
            client.__exit__(None, None, None)


def login_with_csrf(client: TestClient, pat: str = "ibex_pat_test_secret") -> str:
    """POST login and return CSRF token; asserts HTTP 200."""
    login = client.post("/v1/operator/session/login", json={"pat": pat})
    assert login.status_code == 200
    return login.json()["csrf_token"]


def create_operator_app(
    *,
    settings: Settings | None = None,
    validator: StaticTokenValidator | None = None,
):
    """Context manager: patched create_app + TestClient for operator tests."""
    from contextlib import contextmanager

    @contextmanager
    def _cm():
        s = settings or operator_settings()
        v = validator or StaticTokenValidator(
            {
                "ibex_pat_test_secret": ValidateResult(
                    org_id=uuid4(), permissions=OPERATOR_METADATA_READ, user_id="u1"
                )
            }
        )
        with (
            patch("app.main.create_engine", return_value=mock_engine()),
            patch("app.main.create_session_factory", return_value=MagicMock()),
            patch("authclient.revoke.GRPCTokenRevoker", return_value=MagicMock(aclose=AsyncMock())),
            patch("authclient.tokens.GRPCTokenManager", return_value=MagicMock(aclose=AsyncMock())),
            patch(
                "authclient.provider_credentials.GRPCProviderCredentialManager",
                return_value=MagicMock(aclose=AsyncMock()),
            ),
        ):
            app = create_app(
                settings=s,
                validator=v,
                runtime=ApiRuntimeOverrides(rate_limiter=InMemoryRateLimiter()),
            )
            with TestClient(app) as client:
                yield app, client

    return _cm()


@dataclass(frozen=True)
class StepUpClaimOptions:
    """Explicit claims for a minted local development step-up proof."""

    org_id: object
    subject: str
    session_id: str
    action: str
    permissions: int = ORG_SETTINGS_WRITE
    ttl_seconds: int = 300


@dataclass(frozen=True)
class StepUpSessionOptions:
    """Overrides for a step-up proof derived from an access session cookie."""

    action: str
    permissions: int = ORG_SETTINGS_WRITE
    session_id: str | None = None
    subject: str | None = None
    org_id: object | None = None
    ttl_seconds: int = 300


def mint_step_up_claims(settings: Settings, options: StepUpClaimOptions) -> str:
    """Mint a local development step-up proof bound to explicit session claims."""
    secret = secret_or_none(settings.jwt_hmac_secret) or HMAC_SECRET
    return issue_token_opts(
        TokenIssueOpts(
            secret=secret,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            org_id=options.org_id,  # type: ignore[arg-type]
            permissions=options.permissions,
            subject=options.subject,
            session_kind=SESSION_KIND_STEP_UP,
            ttl_seconds=options.ttl_seconds,
            session_id=options.session_id,
            action=options.action,
        )
    )


def mint_step_up_for_session(
    settings: Settings,
    access_token: str,
    options: StepUpSessionOptions,
) -> str:
    """Mint a step-up proof matching a local access session cookie."""
    claims = verify_token_opts(
        access_token,
        TokenVerifyOpts(
            secret=secret_or_none(settings.jwt_hmac_secret) or HMAC_SECRET,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            expect_kind=SESSION_KIND_ACCESS,
        ),
    )
    return mint_step_up_claims(
        settings,
        StepUpClaimOptions(
            org_id=options.org_id if options.org_id is not None else claims.org_id,
            subject=options.subject if options.subject is not None else claims.sub,
            session_id=(
                options.session_id
                if options.session_id is not None
                else claims.session_id
            ),
            action=options.action,
            permissions=options.permissions,
            ttl_seconds=options.ttl_seconds,
        ),
    )
