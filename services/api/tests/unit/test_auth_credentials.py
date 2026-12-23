"""Per-org AuthService credential lookup tests (ADR-0103)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from authclient.errors import AuthFailedError
from pydantic import SecretStr, ValidationError

from app.auth.credentials import (
    MAX_CREDENTIAL_ORGS,
    OrgAuthCredentials,
    auth_credential_for,
    parse_auth_credentials,
)
from app.auth.session_refresh import (
    AuthRPC,
    _service_token_for,
    refresh_operator_session,
    validate_operator_session,
)
from app.config import Settings
from tests.unit.session_refresh_test_support import (
    _patch_channel,
    _proto_string,
    _session_token,
)


def _entry(org_id: str, lifecycle: str, issue: str) -> dict[str, str]:
    return {"org_id": org_id, "lifecycle_token": lifecycle, "issue_token": issue}


LIFECYCLE = "lifecycle-credential-0123456789abcdef0123456789"
ISSUE = "issue-credential-0123456789abcdef0123456789abcd"
OTHER_LIFECYCLE = "other-lifecycle-0123456789abcdef0123456789abc"
OTHER_ISSUE = "other-issue-0123456789abcdef0123456789abcdef"


def _non_dev_kwargs() -> dict[str, object]:
    return {
        "environment": "staging",
        "operator_feature_enabled": True,
        "jwt_public_keys_pem": "configured",
        "redis_url": "redis://localhost",
        "dashboard_csrf_secret": "configured",
        "operator_cursor_secret": "cursor-secret-for-tests-32-bytes-min!!",
        "cookie_secure": True,
        "auth_grpc_ca_file": "/etc/ibex/auth-grpc-ca.pem",
    }


def test_parse_auth_credentials_selects_exact_org() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    raw = json.dumps(
        [
            _entry(org_a, LIFECYCLE, ISSUE),
            _entry(org_b, OTHER_LIFECYCLE, OTHER_ISSUE),
        ]
    )
    creds = parse_auth_credentials(raw)
    assert creds[org_a] == OrgAuthCredentials(LIFECYCLE, ISSUE)
    assert creds[org_b] == OrgAuthCredentials(OTHER_LIFECYCLE, OTHER_ISSUE)
    assert auth_credential_for(creds, org_a) == OrgAuthCredentials(LIFECYCLE, ISSUE)
    assert auth_credential_for(creds, str(uuid4())) is None
    assert auth_credential_for(creds, "not-a-uuid") is None
    assert LIFECYCLE not in repr(creds[org_a])


def test_parse_auth_credentials_rejects_invalid_and_duplicate_entries() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    cases = [
        "not json",
        json.dumps({"org_id": org_a}),
        json.dumps([_entry(org_a, LIFECYCLE, ISSUE), _entry(org_a, OTHER_LIFECYCLE, OTHER_ISSUE)]),
        json.dumps([_entry(org_a, LIFECYCLE, ISSUE), _entry(org_b, LIFECYCLE, OTHER_ISSUE)]),
        json.dumps([_entry(org_a, LIFECYCLE, LIFECYCLE)]),
        json.dumps([_entry(org_a, "short", ISSUE)]),
        json.dumps([{**_entry(org_a, LIFECYCLE, ISSUE), "extra": "x"}]),
        json.dumps([_entry("not-a-uuid", LIFECYCLE, ISSUE)]),
        json.dumps([_entry(org_a, 123, ISSUE)]),
        json.dumps([_entry(123, LIFECYCLE, ISSUE)]),
        json.dumps([_entry(org_a, "x" * 31 + "\n", ISSUE)]),
    ]
    for raw in cases:
        with pytest.raises(ValueError) as exc:
            parse_auth_credentials(raw)
        assert LIFECYCLE not in str(exc.value)
        assert ISSUE not in str(exc.value)
        assert raw not in str(exc.value)


def test_parse_auth_credentials_rejects_oversized_input() -> None:
    with pytest.raises(ValueError, match="maximum size"):
        parse_auth_credentials("[" + " " * (256 * 1024) + "]")


def test_parse_auth_credentials_rejects_too_many_organizations() -> None:
    payload = [{} for _ in range(MAX_CREDENTIAL_ORGS + 1)]
    with pytest.raises(ValueError, match="at most"):
        parse_auth_credentials(json.dumps(payload))


def test_service_token_for_requires_expected_org() -> None:
    with pytest.raises(AuthFailedError, match="missing expected org"):
        _service_token_for(AuthRPC("127.0.0.1:1"), "", "lifecycle")


@pytest.mark.parametrize("raw", ["[]", "[ ]"])
def test_settings_rejects_empty_map_without_legacy_tokens(raw: str) -> None:
    kwargs = {"auth_credentials_raw": SecretStr(raw), **_non_dev_kwargs()}
    with pytest.raises(ValidationError, match="IBEX_AUTH_LIFECYCLE_TOKEN"):
        Settings(**kwargs)


def test_settings_per_org_map_validates_without_legacy_tokens() -> None:
    org = str(uuid4())
    raw = json.dumps([_entry(org, LIFECYCLE, ISSUE)])
    settings = Settings(auth_credentials_raw=SecretStr(raw), **_non_dev_kwargs())
    assert settings.auth_credentials[org] == OrgAuthCredentials(LIFECYCLE, ISSUE)
    assert LIFECYCLE not in repr(settings)
    assert ISSUE not in str(settings)
    assert LIFECYCLE not in settings.model_dump_json()


def test_settings_rejects_partial_legacy_pair() -> None:
    org = str(uuid4())
    raw = json.dumps([_entry(org, LIFECYCLE, ISSUE)])
    kwargs = {
        "auth_lifecycle_token": LIFECYCLE,
        "auth_credentials_raw": SecretStr(raw),
        **_non_dev_kwargs(),
    }
    with pytest.raises(ValidationError, match="must be set together"):
        Settings(**kwargs)


def test_settings_rejects_short_legacy_token() -> None:
    kwargs = {
        "auth_lifecycle_token": "short",
        "auth_issue_token": ISSUE,
        **_non_dev_kwargs(),
    }
    with pytest.raises(ValidationError, match="32-512 bytes"):
        Settings(**kwargs)


def test_settings_rejects_malformed_map_without_echoing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = json.dumps([_entry("not-a-uuid", LIFECYCLE, ISSUE)])
    monkeypatch.setenv("IBEX_API_AUTH_CREDENTIALS", raw)
    with pytest.raises(ValueError) as exc:
        Settings(**_non_dev_kwargs())
    assert LIFECYCLE not in str(exc.value)
    assert ISSUE not in str(exc.value)
    # A plain ValueError carries only the parser message; a ValidationError
    # would serialize the raw environment input through exc.json().
    assert not isinstance(exc.value, ValidationError)


def test_settings_rejects_identical_legacy_pair() -> None:
    kwargs = {
        "auth_lifecycle_token": LIFECYCLE,
        "auth_issue_token": LIFECYCLE,
        **_non_dev_kwargs(),
    }
    with pytest.raises(ValidationError, match="must differ"):
        Settings(**kwargs)


def test_settings_reads_environment_map(monkeypatch: pytest.MonkeyPatch) -> None:
    org = str(uuid4())
    raw = json.dumps([_entry(org, LIFECYCLE, ISSUE)])
    monkeypatch.setenv("IBEX_API_AUTH_CREDENTIALS", raw)
    monkeypatch.delenv("IBEX_AUTH_LIFECYCLE_TOKEN", raising=False)
    monkeypatch.delenv("IBEX_AUTH_ISSUE_TOKEN", raising=False)
    settings = Settings(**_non_dev_kwargs())
    assert settings.auth_credentials[org].issue_token == ISSUE
    assert settings.auth_credentials_raw is not None
    assert raw not in repr(settings)


def test_service_token_selection_precedence_and_fail_closed() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    creds = parse_auth_credentials(json.dumps([_entry(org_a, LIFECYCLE, ISSUE)]))
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        org_credentials=creds,
    )
    assert _service_token_for(rpc, org_a, "lifecycle") == LIFECYCLE
    assert _service_token_for(rpc, org_a, "issue") == ISSUE
    # Unmapped org falls back to the legacy pair when present.
    assert _service_token_for(rpc, org_b, "lifecycle") == rpc.lifecycle_token
    assert _service_token_for(rpc, org_b, "issue") == rpc.issue_token
    # Without a legacy value it fails closed with the generic invalid-session
    # error, not a distinguishable configuration error (no /me org oracle).
    no_legacy = AuthRPC("127.0.0.1:50051", "", org_credentials=creds)
    with pytest.raises(AuthFailedError, match="invalid session credential"):
        _service_token_for(no_legacy, org_b, "lifecycle")


@pytest.mark.asyncio
async def test_lifecycle_uses_mapped_org_credential_and_fails_closed() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    creds = parse_auth_credentials(json.dumps([_entry(org_a, LIFECYCLE, ISSUE)]))
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        org_credentials=creds,
    )
    stub = AsyncMock(
        return_value=(
            _proto_string(1, "subject")
            + _proto_string(2, org_a)
            + _proto_string(4, "sid")
            + _proto_string(5, "jti")
        )
    )
    with _patch_channel(stub):
        await validate_operator_session(rpc, access_token=_session_token(org_a))
    assert stub.await_args.kwargs["metadata"] == (
        ("x-ibex-service-token", LIFECYCLE),
        ("x-ibex-expected-org", org_a),
    )

    no_legacy = AuthRPC("127.0.0.1:50051", "", org_credentials=creds)
    with pytest.raises(AuthFailedError, match="invalid session credential"):
        await validate_operator_session(no_legacy, access_token=_session_token(org_b))


@pytest.mark.asyncio
async def test_refresh_uses_mapped_issue_credential_and_expected_org() -> None:
    org_a = str(uuid4())
    creds = parse_auth_credentials(json.dumps([_entry(org_a, LIFECYCLE, ISSUE)]))
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        org_credentials=creds,
    )
    stub = AsyncMock(return_value=_proto_string(1, "access") + _proto_string(2, "refresh"))
    with _patch_channel(stub):
        pair = await refresh_operator_session(rpc, refresh_token=_session_token(org_a))
    assert pair.access_token == "access"
    assert stub.await_args.kwargs["metadata"] == (
        ("x-ibex-service-token", ISSUE),
        ("x-ibex-expected-org", org_a),
    )
