"""HTTP surface with the PolicySnapshot evaluator wired: allow, deny, audit."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from authclient.policy_snapshot import (
    PolicySnapshotDeniedError,
    PolicySnapshotUnavailableError,
)
from mcp_gateway import GatewayPrincipal

from app.policy_snapshot import (
    PolicySnapshotEnvelope,
    PolicySnapshotMalformedError,
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
    build_policy_snapshot_verifier,
    parse_policy_key_set_json,
)
from app.protocol import MCP_PROTOCOL_VERSION_HEADER, PROTOCOL_VERSION_LATEST
from tests.fixtures import (
    AGENT,
    ORG,
    ORG_B,
    SESSION_ID,
    STATIC_PRINCIPALS,
    TOKEN_A,
    TOKEN_NO_SCOPE,
    AppOptions,
    make_app,
    make_settings,
)
from tests.policy_snapshot_support import (
    TEST_KEY_ID,
    StaticSnapshotFetcher,
    envelope_for_principal,
    public_keys_json,
    sign_claims,
    signed_claims,
)


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        MCP_PROTOCOL_VERSION_HEADER: PROTOCOL_VERSION_LATEST,
    }


def _handshake(client: Any, token: str) -> dict[str, str]:
    headers = _headers(token)
    assert client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION_LATEST,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
    ).status_code in (200, 202)
    client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    return headers


def _call(client: Any, headers: dict[str, str], name: str, arguments: dict[str, Any]):
    return client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )


def _snapshot_settings(**overrides: object):
    values: dict[str, object] = {"policy_public_keys": public_keys_json()}
    values.update(overrides)
    return make_settings(**values)


def test_http_snapshot_allow_audits_rich_durable_fields() -> None:
    fetcher = StaticSnapshotFetcher(dict(STATIC_PRINCIPALS))
    client, sink = make_app(
        AppOptions(settings=_snapshot_settings(), snapshot_fetcher=fetcher)
    )
    with client:
        headers = _handshake(client, TOKEN_A)
        called = _call(client, headers, "session.get", {"session_id": str(SESSION_ID)})

    assert called.status_code in (200, 202), called.text
    assert str(SESSION_ID) in called.text
    assert TOKEN_A not in called.text
    assert fetcher.calls == [(TOKEN_A, str(AGENT))]
    event = next(
        item for item in sink.events if item.tool_name == "session.get" and item.success
    )
    assert event.decision == "allow"
    assert event.scope == "operator.read"
    assert event.scope_ok is True
    assert event.descriptor_hash.startswith("sha256:")
    assert event.policy_source == "policy_snapshot"
    assert event.policy_snapshot_id
    assert len(event.policy_snapshot_digest) == 64
    assert event.policy_epoch >= 1
    row = event.as_clickhouse_row()
    assert row["descriptor_hash"] == event.descriptor_hash
    assert row["decision"] == "allow"
    assert row["policy_snapshot_id"] == event.policy_snapshot_id
    assert TOKEN_A not in json.dumps(row)


def test_http_snapshot_missing_scope_is_permission_denied() -> None:
    fetcher = StaticSnapshotFetcher(dict(STATIC_PRINCIPALS))
    client, sink = make_app(AppOptions(snapshot_fetcher=fetcher, settings=_snapshot_settings()))
    with client:
        headers = _handshake(client, TOKEN_NO_SCOPE)
        called = _call(client, headers, "session.get", {"session_id": str(SESSION_ID)})
    assert "permission_denied" in called.text
    assert '"isError":true' in called.text.replace(" ", "")
    event = next(item for item in sink.events if item.error_code == "permission_denied")
    assert event.decision == "deny"
    assert event.policy_source == "policy_snapshot"
    assert event.policy_snapshot_id
    assert len(event.policy_snapshot_digest) == 64
    assert event.policy_epoch >= 1
    assert event.as_clickhouse_row()["policy_snapshot_id"] == event.policy_snapshot_id


def test_http_snapshot_cross_tenant_claims_are_denied() -> None:
    principal = STATIC_PRINCIPALS[TOKEN_A]
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            GatewayPrincipal(
                org_id=ORG_B,
                permissions=p.permissions,
                principal_id=p.principal_id,
                token_id=p.token_id,
            ),
            agent,
        ),
    )
    client, sink = make_app(AppOptions(snapshot_fetcher=fetcher, settings=_snapshot_settings()))
    with client:
        headers = _handshake(client, TOKEN_A)
        called = _call(client, headers, "session.get", {"session_id": str(SESSION_ID)})
    assert "policy snapshot org mismatch" in called.text
    assert str(ORG_B) not in called.text
    assert any(
        event.error_code == "permission_denied" and event.decision == "deny"
        for event in sink.events
    )


def test_http_snapshot_issuance_denied_and_unavailable_fail_closed() -> None:
    denied_fetcher = StaticSnapshotFetcher(
        dict(STATIC_PRINCIPALS), error=PolicySnapshotDeniedError()
    )
    client, _ = make_app(
        AppOptions(snapshot_fetcher=denied_fetcher, settings=_snapshot_settings())
    )
    with client:
        headers = _handshake(client, TOKEN_A)
        called = _call(client, headers, "session.get", {"session_id": str(SESSION_ID)})
    assert "permission_denied" in called.text

    down_fetcher = StaticSnapshotFetcher(
        dict(STATIC_PRINCIPALS), error=PolicySnapshotUnavailableError()
    )
    client, sink = make_app(
        AppOptions(snapshot_fetcher=down_fetcher, settings=_snapshot_settings())
    )
    with client:
        headers = _handshake(client, TOKEN_A)
        called = _call(client, headers, "session.get", {"session_id": str(SESSION_ID)})
    assert "policy_unavailable" in called.text
    assert any(event.error_code == "policy_unavailable" for event in sink.events)


def test_http_snapshot_revoked_key_is_denied() -> None:
    settings = _snapshot_settings(policy_revoked_key_ids=TEST_KEY_ID)
    client, sink = make_app(
        AppOptions(settings=settings, snapshot_fetcher=StaticSnapshotFetcher(dict(STATIC_PRINCIPALS)))
    )
    with client:
        headers = _handshake(client, TOKEN_A)
        called = _call(client, headers, "session.get", {"session_id": str(SESSION_ID)})
    assert "policy snapshot key revoked" in called.text
    assert any(event.error_code == "permission_denied" for event in sink.events)
    assert str(ORG) not in called.text


def test_policy_snapshot_verifier_rejects_bad_public_inputs() -> None:
    org = str(ORG)
    wire = sign_claims(signed_claims(org_id=org, subject_id="user-a", agent_id="", permissions=0))
    envelope = PolicySnapshotEnvelope(wire.algorithm, wire.key_id, wire.payload, wire.signature)
    params = {"expected_org_id": org, "expected_agent_id": "", "expected_subject_id": "user-a"}
    keys = parse_policy_key_set_json(public_keys_json())
    verifier = PolicySnapshotVerifier(PolicySnapshotVerifierConfig(keys=keys))

    for bad in (None, {}, object(), SimpleNamespace()):
        with pytest.raises(PolicySnapshotMalformedError):
            verifier.verify(bad, **params)

    mapping = {
        "algorithm": wire.algorithm,
        "key_id": wire.key_id,
        "payload": wire.payload,
        "signature": wire.signature,
    }
    claims = verifier.verify(mapping, **params)
    assert claims.org_id == org

    for bad_return in (1800000000, None):
        clock = Mock(return_value=bad_return)
        bad_clock = PolicySnapshotVerifier(PolicySnapshotVerifierConfig(keys=keys, clock=clock))
        with pytest.raises(ValueError, match="return a datetime"):
            bad_clock.verify(envelope, **params)


def test_policy_key_set_json_rejects_non_string_inputs() -> None:
    for bad_raw in (123, ["x"], {"a": "b"}, None):
        with pytest.raises(TypeError, match="JSON object string"):
            parse_policy_key_set_json(bad_raw)
    for bad_json in (123, ["x"]):
        with pytest.raises(ValueError, match="JSON object string"):
            build_policy_snapshot_verifier(bad_json)  # type: ignore[arg-type]
