"""Served-org scope declaration and API credential selection tests (P2)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from authclient.errors import AuthFailedError
from pydantic import SecretStr, ValidationError

from app.auth.credentials import parse_auth_credentials
from app.auth.served_orgs import (
    MAX_SERVED_ORGS,
    parse_served_orgs,
    resolve_served_orgs,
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

LIFECYCLE = "lifecycle-credential-0123456789abcdef0123456789"
ISSUE = "issue-credential-0123456789abcdef0123456789abcd"
OTHER_LIFECYCLE = "other-lifecycle-0123456789abcdef0123456789abc"
OTHER_ISSUE = "other-issue-0123456789abcdef0123456789abcdef"


def _entry(org_id: str, lifecycle: str, issue: str) -> dict[str, str]:
    return {"org_id": org_id, "lifecycle_token": lifecycle, "issue_token": issue}


def _map(*entries: dict[str, str]) -> SecretStr:
    return SecretStr(json.dumps(list(entries)))


def test_parse_served_orgs_blank_is_unset() -> None:
    assert parse_served_orgs("") is None
    assert parse_served_orgs("   ") is None


def test_parse_served_orgs_accepts_canonical_orgs() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    served = parse_served_orgs(json.dumps([org_a, org_b]))
    assert served == frozenset({org_a, org_b})


def test_parse_served_orgs_rejects_empty_list() -> None:
    with pytest.raises(ValueError, match="at least one organization") as exc:
        parse_served_orgs("[]")
    assert "IBEX_API_SERVED_ORGS" in str(exc.value)


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("not json", "valid JSON"),
        ("{}", "JSON list"),
        (json.dumps([123]), "canonical UUID"),
        (json.dumps(["not-a-uuid"]), "canonical UUID"),
        (json.dumps([str(uuid4()).upper()]), "canonical UUID"),
        (json.dumps([f" {uuid4()}"]), "canonical UUID"),
    ],
)
def test_parse_served_orgs_rejects_malformed(raw: str, match: str) -> None:
    with pytest.raises(ValueError, match=match) as exc:
        parse_served_orgs(raw)
    assert "IBEX_API_SERVED_ORGS" in str(exc.value)
    assert raw not in str(exc.value)


def test_parse_served_orgs_rejects_duplicates_and_bounds() -> None:
    org = str(uuid4())
    with pytest.raises(ValueError, match="entry 1 repeats an organization") as exc:
        parse_served_orgs(json.dumps([org, org]))
    assert org not in str(exc.value)
    too_many = [str(uuid4()) for _ in range(MAX_SERVED_ORGS + 1)]
    with pytest.raises(ValueError, match="at most"):
        parse_served_orgs(json.dumps(too_many))
    with pytest.raises(ValueError, match="maximum size"):
        parse_served_orgs("[" + " " * (64 * 1024) + "]")


def test_resolve_served_orgs_defaults_to_map_keys() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    creds = parse_auth_credentials(
        json.dumps(
            [
                _entry(org_a, LIFECYCLE, ISSUE),
                _entry(org_b, OTHER_LIFECYCLE, OTHER_ISSUE),
            ]
        )
    )
    assert resolve_served_orgs("", creds) == frozenset({org_a, org_b})
    assert resolve_served_orgs("", {}) is None


def test_resolve_served_orgs_accepts_scope_superset() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    creds = parse_auth_credentials(json.dumps([_entry(org_a, LIFECYCLE, ISSUE)]))
    assert resolve_served_orgs(json.dumps([org_a, org_b]), creds) == frozenset(
        {org_a, org_b}
    )


def test_resolve_served_orgs_rejects_map_key_outside_scope() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    creds = parse_auth_credentials(json.dumps([_entry(org_b, LIFECYCLE, ISSUE)]))
    with pytest.raises(ValueError) as exc:
        resolve_served_orgs(json.dumps([org_a]), creds)
    message = str(exc.value)
    assert "IBEX_API_AUTH_CREDENTIALS entry 0" in message
    assert "IBEX_API_SERVED_ORGS" in message
    assert LIFECYCLE not in message
    assert ISSUE not in message
    assert org_a not in message
    assert org_b not in message


def test_settings_scope_defaults_and_explicit_are_validated() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    raw_map = _map(_entry(org_a, LIFECYCLE, ISSUE))
    default_settings = Settings(auth_credentials_raw=raw_map)
    assert default_settings.auth_served_orgs == frozenset({org_a})

    scoped = Settings(
        auth_credentials_raw=raw_map,
        auth_served_orgs_raw=json.dumps([org_a, org_b]),
    )
    assert scoped.auth_served_orgs == frozenset({org_a, org_b})

    with pytest.raises(ValueError) as exc:
        Settings(
            auth_credentials_raw=raw_map,
            auth_served_orgs_raw=json.dumps([org_b]),
        )
    assert "IBEX_API_AUTH_CREDENTIALS entry 0" in str(exc.value)
    assert LIFECYCLE not in str(exc.value)
    assert ISSUE not in str(exc.value)


@pytest.mark.parametrize("raw_scope", ["[]", "not json", json.dumps(["bad"])])
def test_settings_rejects_malformed_or_empty_scope_without_echo(
    raw_scope: str,
) -> None:
    org = str(uuid4())
    kwargs = {"auth_served_orgs_raw": raw_scope}
    if raw_scope != "[]":
        kwargs["auth_credentials_raw"] = _map(_entry(org, LIFECYCLE, ISSUE))
    with pytest.raises(ValueError) as exc:
        Settings(**kwargs)
    assert not isinstance(exc.value, ValidationError)
    assert "IBEX_API_SERVED_ORGS" in str(exc.value)
    assert LIFECYCLE not in str(exc.value)
    assert raw_scope not in str(exc.value)


def test_settings_legacy_with_explicit_scope_starts_without_map() -> None:
    org = str(uuid4())
    settings = Settings(auth_served_orgs_raw=json.dumps([org]))
    assert settings.auth_credentials == {}
    assert settings.auth_served_orgs == frozenset({org})


def test_service_token_for_invalid_org_with_served_scope_fails_generic() -> None:
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        served_orgs=frozenset({str(uuid4())}),
    )
    with pytest.raises(AuthFailedError, match="invalid session credential"):
        _service_token_for(rpc, "not-a-uuid", "lifecycle")


def test_settings_reads_served_orgs_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    monkeypatch.setenv("IBEX_API_AUTH_CREDENTIALS", json.dumps([_entry(org_a, LIFECYCLE, ISSUE)]))
    monkeypatch.setenv("IBEX_API_SERVED_ORGS", json.dumps([org_a, org_b]))
    settings = Settings()
    assert settings.auth_served_orgs == frozenset({org_a, org_b})


def test_service_token_for_enforces_served_orgs_in_legacy_mode() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        served_orgs=frozenset({org_a}),
    )
    assert _service_token_for(rpc, org_a, "lifecycle") == rpc.lifecycle_token
    assert _service_token_for(rpc, org_a, "issue") == rpc.issue_token
    for purpose in ("lifecycle", "issue"):
        with pytest.raises(AuthFailedError, match="invalid session credential"):
            _service_token_for(rpc, org_b, purpose)


def test_service_token_for_rejects_served_org_outside_map() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    creds = parse_auth_credentials(
        json.dumps(
            [
                _entry(org_a, LIFECYCLE, ISSUE),
                _entry(org_b, OTHER_LIFECYCLE, OTHER_ISSUE),
            ]
        )
    )
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        org_credentials=creds,
        served_orgs=frozenset({org_a}),
    )
    assert _service_token_for(rpc, org_a, "lifecycle") == LIFECYCLE
    # org_b has a mapped credential but is outside the explicit served scope;
    # removing the scope check would return that credential.
    with pytest.raises(AuthFailedError, match="invalid session credential"):
        _service_token_for(rpc, org_b, "lifecycle")


@pytest.mark.asyncio
async def test_out_of_scope_org_fails_generically_before_auth_call() -> None:
    org_a, org_b = str(uuid4()), str(uuid4())
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        served_orgs=frozenset({org_a}),
    )
    stub = AsyncMock()
    with _patch_channel(stub):
        with pytest.raises(AuthFailedError, match="invalid session credential"):
            await validate_operator_session(rpc, access_token=_session_token(org_b))
        with pytest.raises(AuthFailedError, match="invalid session credential"):
            await refresh_operator_session(rpc, refresh_token=_session_token(org_b))
    assert stub.await_count == 0


@pytest.mark.asyncio
async def test_in_scope_legacy_org_still_calls_auth_with_legacy_pair() -> None:
    org_a = str(uuid4())
    rpc = AuthRPC(
        "127.0.0.1:50051",
        "legacy-lifecycle-token-0123456789abcdef",
        issue_token="legacy-issue-token-0123456789abcdef0123",
        served_orgs=frozenset({org_a}),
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
        ("x-ibex-service-token", rpc.lifecycle_token),
        ("x-ibex-expected-org", org_a),
    )
