"""API served-org scope enforcement on PAT/bearer paths (P2)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from authclient.permissions import ADMIN, ORG_SETTINGS_WRITE
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.client import StaticTokenValidator, ValidateResult
from app.auth.session_refresh import CreateStepUpParams, IssuedStepUp
from app.config import Settings
from app.deps import org_session
from app.errors import ApiError
from app.main import create_app
from app.routers.step_up import _issue_proof
from tests.unit.operator.conftest import create_operator_app, operator_settings
from tests.unit.org_user_test_support import ApiClientOpts, api_client

LIFECYCLE = "lifecycle-credential-0123456789abcdef0123456789"
ISSUE = "issue-credential-0123456789abcdef0123456789abcd"


class _SessionResult:
    def __init__(self, org_id: object) -> None:
        self._org_id = org_id

    def scalar_one_or_none(self) -> object:
        return self._org_id


class _FakeSession:
    def __init__(self, org_id: object) -> None:
        self._org_id = org_id
        self.calls = 0

    async def execute(self, *_args: object, **_kwargs: object) -> _SessionResult:
        self.calls += 1
        return _SessionResult(self._org_id)


def _scoped_validator(
    *,
    in_org: object,
    out_org: object,
) -> StaticTokenValidator:
    return StaticTokenValidator(
        {
            "in-scope-token": ValidateResult(
                org_id=in_org, permissions=ADMIN, user_id="u1"
            ),
            "out-of-scope-token": ValidateResult(
                org_id=out_org, permissions=ADMIN, user_id="u2"
            ),
        }
    )


def _tenant_client(
    settings: Settings, validator: StaticTokenValidator, in_org: object
) -> tuple[TestClient, _FakeSession]:
    app = create_app(settings=settings, validator=validator)
    session = _FakeSession(in_org)

    async def _session_override():
        yield session

    app.dependency_overrides[org_session] = _session_override
    return TestClient(app), session


def _ping(client: TestClient, token: str):
    return client.get(
        "/v1/tenant/ping",
        headers={"Authorization": f"Bearer {token}"},
    )


def _scoped_api_client(
    token: str, org_id: object, scope: str, *, permissions: int = ADMIN
):
    return api_client(
        ApiClientOpts(
            token=token,
            result=ValidateResult(
                org_id=org_id, permissions=permissions, user_id="u1"
            ),
            auth_served_orgs_raw=scope,
        )
    )


def _assert_same_rejection(out, invalid) -> None:
    assert out.status_code == invalid.status_code == 401
    assert out.json()["error"]["code"] == invalid.json()["error"]["code"]
    assert out.json()["error"]["message"] == invalid.json()["error"]["message"]


def test_require_token_scope_enforcement_and_legacy_unrestricted() -> None:
    in_org, out_org = uuid4(), uuid4()
    settings = Settings(
        database_url=None,
        auth_served_orgs_raw=json.dumps([str(in_org)]),
    )
    validator = _scoped_validator(in_org=in_org, out_org=out_org)
    client, session = _tenant_client(settings, validator, in_org)
    with client:
        invalid = _ping(client, "bad-token")
        out = _ping(client, "out-of-scope-token")
        assert out.status_code == invalid.status_code == 401
        assert out.json()["error"]["code"] == invalid.json()["error"]["code"]
        assert out.json()["error"]["message"] == invalid.json()["error"]["message"]
        assert session.calls == 0
        ok = _ping(client, "in-scope-token")
        assert ok.status_code == 200
        assert session.calls == 1

    legacy = Settings(database_url=None)
    assert legacy.auth_served_orgs is None
    client, session = _tenant_client(legacy, validator, out_org)
    with client:
        ok = _ping(client, "out-of-scope-token")
        assert ok.status_code == 200
        assert session.calls == 1


def test_require_token_map_derived_scope_rejects_other_org() -> None:
    in_org, out_org = uuid4(), uuid4()
    raw_map = json.dumps(
        [{"org_id": str(in_org), "lifecycle_token": LIFECYCLE, "issue_token": ISSUE}]
    )
    settings = Settings(
        database_url=None,
        auth_credentials_raw=SecretStr(raw_map),
    )
    assert settings.auth_served_orgs == frozenset({str(in_org)})
    validator = _scoped_validator(in_org=in_org, out_org=out_org)
    client, session = _tenant_client(settings, validator, in_org)
    with client:
        invalid = _ping(client, "bad-token")
        out = _ping(client, "out-of-scope-token")
        assert out.status_code == invalid.status_code == 401
        assert out.json()["error"]["code"] == invalid.json()["error"]["code"]
        assert out.json()["error"]["message"] == invalid.json()["error"]["message"]
        assert session.calls == 0
        ok = _ping(client, "in-scope-token")
        assert ok.status_code == 200
        assert session.calls == 1


def test_login_pat_out_of_scope_matches_invalid_and_sets_no_cookie() -> None:
    in_org, out_org = uuid4(), uuid4()
    scope = json.dumps([str(in_org)])
    with _scoped_api_client(
        "ibex_pat_out", out_org, scope
    ) as (client, _res, _pub):
        invalid = client.post(
            "/v1/operator/session/login", json={"pat": "ibex_pat_wrong"}
        )
        out = client.post(
            "/v1/operator/session/login", json={"pat": "ibex_pat_out"}
        )
        _assert_same_rejection(out, invalid)
        assert "set-cookie" not in out.headers
        assert "set-cookie" not in invalid.headers

    with _scoped_api_client(
        "ibex_pat_in", in_org, scope
    ) as (client, _res, _pub):
        ok = client.post(
            "/v1/operator/session/login", json={"pat": "ibex_pat_in"}
        )
        assert ok.status_code == 200
        assert "set-cookie" in ok.headers


def test_login_out_of_scope_does_not_call_auth_service_in_staging() -> None:
    in_org, out_org = uuid4(), uuid4()
    settings = operator_settings(
        environment="staging",
        jwt_hmac_secret=None,
        jwt_public_keys_pem="configured",
        redis_url="redis://localhost",
        cookie_secure=True,
        auth_served_orgs_raw=json.dumps([str(in_org)]),
    )
    validator = StaticTokenValidator(
        {
            "ibex_pat_out": ValidateResult(
                org_id=out_org, permissions=ADMIN, user_id="u1"
            )
        }
    )
    auth_call = AsyncMock()
    with (
        create_operator_app(settings=settings, validator=validator) as (
            _app,
            client,
        ),
        patch(
            "app.routers.session.issue_operator_session", new=auth_call
        ),
    ):
        response = client.post(
            "/v1/operator/session/login", json={"pat": "ibex_pat_out"}
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    assert "set-cookie" not in response.headers
    auth_call.assert_not_awaited()


def test_me_bearer_out_of_scope_matches_invalid_token() -> None:
    in_org, out_org = uuid4(), uuid4()
    scope = json.dumps([str(in_org)])
    with _scoped_api_client("pat-out", out_org, scope) as (client, _res, _pub):
        invalid = client.get(
            "/v1/operator/session/me",
            headers={"Authorization": "Bearer wrong"},
        )
        out = client.get(
            "/v1/operator/session/me",
            headers={"Authorization": "Bearer pat-out"},
        )
        _assert_same_rejection(out, invalid)

    with _scoped_api_client("pat-in", in_org, scope) as (client, _res, _pub):
        ok = client.get(
            "/v1/operator/session/me",
            headers={"Authorization": "Bearer pat-in"},
        )
        assert ok.status_code == 200
        assert ok.json()["auth"] == "bearer"


def test_step_up_out_of_scope_matches_invalid_before_auth_and_in_scope_works() -> None:
    in_org, out_org = uuid4(), uuid4()
    scope = json.dumps([str(in_org)])
    out_client = api_client(
        ApiClientOpts(
            token="pat-out",
            result=ValidateResult(
                org_id=out_org,
                permissions=ORG_SETTINGS_WRITE,
                user_id="u1",
                token_id="tok-out",
            ),
            auth_served_orgs_raw=scope,
        )
    )
    auth_call = AsyncMock(
        side_effect=AssertionError("create_step_up must not run")
    )
    with (
        out_client as (client, _res, _pub),
        patch("app.routers.step_up.create_step_up", new=auth_call),
    ):
        invalid = client.post(
            "/v1/auth/step-up",
            json={"action": "org.delete", "code": "123456"},
            headers={"Authorization": "Bearer wrong"},
        )
        out = client.post(
            "/v1/auth/step-up",
            json={"action": "org.delete", "code": "123456"},
            headers={"Authorization": "Bearer pat-out"},
        )
    assert out.status_code == invalid.status_code == 401
    assert out.json()["error"]["code"] == invalid.json()["error"]["code"]
    assert out.json()["error"]["message"] == invalid.json()["error"]["message"]
    auth_call.assert_not_awaited()

    in_client = api_client(
        ApiClientOpts(
            token="pat-in",
            result=ValidateResult(
                org_id=in_org,
                permissions=ORG_SETTINGS_WRITE,
                user_id="u1",
                token_id="tok-in",
            ),
            auth_served_orgs_raw=scope,
        )
    )
    auth_call = AsyncMock(return_value=IssuedStepUp(token="proof-1"))
    with (
        in_client as (client, _res, _pub),
        patch("app.routers.step_up.create_step_up", new=auth_call),
    ):
        ok = client.post(
            "/v1/auth/step-up",
            json={"action": "org.delete", "code": "123456"},
            headers={"Authorization": "Bearer pat-in"},
        )
    assert ok.status_code == 200
    assert ok.json()["token"] == "proof-1"
    auth_call.assert_awaited_once()


@pytest.mark.asyncio
async def test_issue_proof_defense_in_depth_rejects_out_of_scope_org() -> None:
    in_org, out_org = uuid4(), uuid4()
    settings = Settings(
        auth_grpc_addr="127.0.0.1:1",
        auth_served_orgs_raw=json.dumps([str(in_org)]),
    )
    params = CreateStepUpParams(
        subject="u1",
        org_id=str(out_org),
        session_id="sid",
        action="org.delete",
        code="123456",
    )
    auth_call = AsyncMock()
    with (
        patch("app.routers.step_up.create_step_up", new=auth_call),
        pytest.raises(ApiError) as caught,
    ):
        await _issue_proof(settings, params, "ibex_pat_out")
    assert caught.value.code == "INVALID_TOKEN"
    assert caught.value.message == "invalid or revoked token"
    auth_call.assert_not_awaited()
