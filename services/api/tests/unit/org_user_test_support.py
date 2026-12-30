"""Shared helpers for org/user management API unit tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

from authclient.permissions import (
    ADMIN,
    OPERATOR_METADATA_READ,
    OPERATOR_REDACTED_READ,
    USER_MANAGE,
)
from authclient.provider_credentials import FakeProviderCredentialManager
from authclient.revoke import NoopTokenRevoker
from authclient.tokens import FakeTokenManager
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.client import StaticTokenValidator, ValidateResult
from app.authz import load_caller_role
from app.config import Settings
from app.deps import org_session
from app.main import ApiRuntimeOverrides, create_app
from app.rate_limit import InMemoryRateLimiter
from app.revocation_publish import RecordingOrgSuspendPublisher


def owner_result(*, org_id: UUID | None = None, user_id: str | None = None) -> ValidateResult:
    return ValidateResult(
        org_id=org_id or uuid4(),
        permissions=ADMIN | USER_MANAGE | OPERATOR_METADATA_READ | OPERATOR_REDACTED_READ,
        user_id=user_id or str(uuid4()),
    )


def override_org_session(app: FastAPI) -> None:
    async def _session_override():
        yield AsyncMock()

    app.dependency_overrides[org_session] = _session_override


@dataclass(frozen=True)
class ManagedClientOpts:
    org_id: UUID
    role: str = "owner"
    token: str = "owner-token"
    result: ValidateResult | None = None
    publisher: RecordingOrgSuspendPublisher | None = None
    enqueue_calls: list[tuple[str, str]] | None = None
    token_manager: FakeTokenManager | None = None
    provider_credential_manager: FakeProviderCredentialManager | None = None
    environment: str = "development"
    operator_feature_enabled: bool = True
    # Duck-typed ``PostgresIdempotencyLedger`` double for idempotency tests.
    idempotency_ledger: object | None = None


@contextmanager
def managed_org_client(
    opts: ManagedClientOpts,
) -> Iterator[tuple[TestClient, ValidateResult, RecordingOrgSuspendPublisher]]:
    """api_client with org_session + caller role overrides already installed."""
    with api_client(
        ApiClientOpts(
            token=opts.token,
            result=opts.result or owner_result(org_id=opts.org_id),
            publisher=opts.publisher,
            enqueue_calls=opts.enqueue_calls,
            token_manager=opts.token_manager,
            provider_credential_manager=opts.provider_credential_manager,
            environment=opts.environment,
            operator_feature_enabled=opts.operator_feature_enabled,
            idempotency_ledger=opts.idempotency_ledger,
        )
    ) as (client, res, pub):
        override_org_session(client.app)

        async def _role_override():
            return opts.role

        client.app.dependency_overrides[load_caller_role] = _role_override
        try:
            yield client, res, pub
        finally:
            client.app.dependency_overrides.clear()


def bearer_headers(token: str = "owner-token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@contextmanager
def patched_managed_client(
    opts: ManagedClientOpts,
    patch_target: str,
    fake: Any,
) -> Iterator[tuple[TestClient, ValidateResult, RecordingOrgSuspendPublisher]]:
    from unittest.mock import patch

    with (
        managed_org_client(opts) as (client, res, pub),
        patch(patch_target, new=fake),
    ):
        yield client, res, pub


def _hmac_secret_for(environment: str) -> str | None:
    return "h" * 32 if environment == "development" else None


def _ca_file_for(environment: str) -> str | None:
    """Outside development the settings validators require a CA path.

    The file is never read here: these tests patch the RPC that would build a
    channel with it, and only the non-empty string is validated at startup.
    """
    return None if environment == "development" else "/nonexistent/test-ca.pem"


@dataclass(frozen=True)
class ApiClientOpts:
    token: str = "owner-token"
    result: ValidateResult | None = None
    publisher: RecordingOrgSuspendPublisher | None = None
    enqueue_calls: list[tuple[str, str]] | None = None
    token_manager: FakeTokenManager | None = None
    provider_credential_manager: FakeProviderCredentialManager | None = None
    environment: str = "development"
    operator_feature_enabled: bool = True
    idempotency_ledger: object | None = None
    auth_served_orgs_raw: str | None = None


@contextmanager
def api_client(
    opts: ApiClientOpts | None = None,
) -> Iterator[tuple[TestClient, ValidateResult, RecordingOrgSuspendPublisher]]:
    cfg = opts or ApiClientOpts()
    res = cfg.result or owner_result()
    pub = cfg.publisher or RecordingOrgSuspendPublisher()
    calls = cfg.enqueue_calls if cfg.enqueue_calls is not None else []

    def _enqueue(job_id: str, org_id: str) -> None:
        calls.append((job_id, org_id))

    settings = Settings(
        database_url=None,
        operator_feature_enabled=cfg.operator_feature_enabled,
        environment=cfg.environment,
        # Step-up proofs verify locally with HMAC in development; staging sends
        # the opaque proof to AuthService instead, so no local key is set there.
        jwt_hmac_secret=_hmac_secret_for(cfg.environment),
        auth_grpc_ca_file=_ca_file_for(cfg.environment),
        auth_served_orgs_raw=cfg.auth_served_orgs_raw,
    )
    app = create_app(
        settings=settings,
        validator=StaticTokenValidator({cfg.token: res}),
        runtime=ApiRuntimeOverrides(
            token_revoker=NoopTokenRevoker(),
            token_manager=cfg.token_manager or FakeTokenManager(),
            provider_credential_manager=(
                cfg.provider_credential_manager or FakeProviderCredentialManager()
            ),
            org_suspend_publisher=pub,
            enqueue_org_deletion=_enqueue,
            rate_limiter=InMemoryRateLimiter(),
            idempotency_ledger=cfg.idempotency_ledger,  # type: ignore[arg-type]
        ),
    )
    with TestClient(app) as client:
        yield client, res, pub


def sample_org_row(org_id: UUID, **overrides: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    base = {
        "id": org_id,
        "name": "Acme",
        "slug": "acme",
        "tier": "free",
        "status": "active",
        "billing_email": "billing@example.com",
        "settings": {},
        "created_at": now,
        "updated_at": now,
    }
    base.update(overrides)
    return base


def sample_user_row(org_id: UUID, **overrides: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    base = {
        "id": uuid4(),
        "org_id": org_id,
        "email": "user@example.com",
        "name": "User",
        "role": "member",
        "status": "active",
        "created_at": now,
        "updated_at": now,
    }
    base.update(overrides)
    return base
