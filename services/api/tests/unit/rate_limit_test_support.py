"""Shared helpers for management rate-limit unit tests."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from authclient.permissions import OPERATOR_METADATA_READ
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.main import ApiRuntimeOverrides, create_app
from app.rate_limit import InMemoryRateLimiter, RateLimitLimits, management_bucket
from app.session_stub import (
    TokenIssueOpts,
    issue_token_opts,
    mint_csrf_token,
)
from tests.unit.operator.conftest import CSRF_SECRET, HMAC_SECRET, operator_settings

BASE_MINUTE = 1_699_999_980
PAT_A = "ibex_pat_management_a_12345"
PAT_A2 = "ibex_pat_management_a_alt_12345"
PAT_B = "ibex_pat_management_b_12345"


class FakeSessionCM:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, *_exc: object) -> bool:
        return False


@contextmanager
def app_client(
    *,
    settings: Settings | None = None,
    limiter: object | None = None,
    validator: StaticTokenValidator | None = None,
    client: tuple[str, int] = ("testclient", 50000),
):
    cfg = settings or operator_settings(database_url=None)
    val = validator or StaticTokenValidator({})
    runtime = ApiRuntimeOverrides(rate_limiter=limiter) if limiter is not None else None
    fake_auth_client = MagicMock()
    fake_auth_client.aclose = AsyncMock()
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
            yield app, test_client


def validator_for(*, orgs: dict[str, UUID]) -> StaticTokenValidator:
    return StaticTokenValidator(
        {
            token: ValidateResult(
                org_id=org,
                permissions=OPERATOR_METADATA_READ,
                user_id=f"user-{token[-4:]}",
            )
            for token, org in orgs.items()
        }
    )


def bearer_headers(token: str = PAT_A) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def manage_limiter(limit: int = 2) -> InMemoryRateLimiter:
    return InMemoryRateLimiter(
        limits=RateLimitLimits(login_per_minute=30, management_per_minute=limit),
        clock=lambda: float(BASE_MINUTE),
    )


def exhausted_org_limiter(org: UUID, *, limit: int = 1) -> InMemoryRateLimiter:
    limiter = manage_limiter(limit=limit)
    asyncio.run(limiter.check("management", management_bucket(org)))
    return limiter


def patch_org_session(org: UUID):
    session = MagicMock()
    session.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=org))
    )
    cm = FakeSessionCM(session)
    return patch("app.deps.session_with_org", return_value=cm), session


def session_token(kind: str, org: UUID, subject: str = "user-1") -> str:
    return issue_token_opts(
        TokenIssueOpts(
            secret=HMAC_SECRET,
            issuer="ibex-harness",
            audience="ibex-dashboard",
            org_id=org,
            permissions=OPERATOR_METADATA_READ,
            subject=subject,
            session_kind=kind,
            ttl_seconds=300,
        )
    )


def csrf_pair() -> tuple[str, dict[str, str]]:
    csrf = mint_csrf_token(secret=CSRF_SECRET)
    return csrf, {"X-CSRF-Token": csrf}


def set_session_proof(
    client: TestClient,
    *,
    cookie_name: str,
    token: str,
    origin: str | None = None,
) -> dict[str, str]:
    csrf, headers = csrf_pair()
    client.cookies.set(cookie_name, token)
    client.cookies.set("ibex_csrf", csrf)
    if origin is not None:
        headers["Origin"] = origin
    return headers


@dataclass(frozen=True, slots=True)
class OverLimitSessionSpec:
    cookie_name: str
    token: str
    settings: Settings | None = None
    origin: str | None = None


@contextmanager
def over_limit_session_client(org: UUID, spec: OverLimitSessionSpec):
    limiter = exhausted_org_limiter(org)
    with app_client(settings=spec.settings, limiter=limiter) as (_app, client):
        headers = set_session_proof(
            client,
            cookie_name=spec.cookie_name,
            token=spec.token,
            origin=spec.origin,
        )
        yield client, headers


def staging_operator_settings(public_keys_pem: str) -> Settings:
    return operator_settings(
        database_url=None,
        environment="staging",
        jwt_hmac_secret=None,
        jwt_public_keys_pem=public_keys_pem,
        operator_feature_enabled=True,
        redis_url="redis://127.0.0.1:6379/0",
        cookie_secure=True,
    )


def rsa_keypair() -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    pub_pem = (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    return key, pub_pem


@dataclass(frozen=True, slots=True)
class RsaTokenSpec:
    org: UUID
    kind: str
    kid: str = "v1"
    issuer: str = "ibex-harness"
    audience: str = "ibex-dashboard"
    expires_in: int = 300


def rsa_signed_token(key: rsa.RSAPrivateKey, spec: RsaTokenSpec) -> str:
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    now = int(time.time())
    header = b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": spec.kid}).encode())
    payload = b64(
        json.dumps(
            {
                "iss": spec.issuer,
                "aud": spec.audience,
                "sub": "user-1",
                "org_id": str(spec.org),
                "permissions": OPERATOR_METADATA_READ,
                "session_kind": spec.kind,
                "iat": now - 1,
                "exp": now + spec.expires_in,
                "jti": "jti-test",
                "sid": "sid-test",
                "fid": "fid-test",
            }
        ).encode()
    )
    body = f"{header}.{payload}"
    sig = b64(key.sign(body.encode("ascii"), padding.PKCS1v15(), hashes.SHA256()))
    return f"{body}.{sig}"


def assert_rate_limited_429(response) -> dict:
    assert response.status_code == 429
    body = response.json()["error"]
    assert body["code"] == "RATE_LIMITED"
    assert response.headers.get("retry-after") == "60"
    assert "set-cookie" not in response.headers
    return body
