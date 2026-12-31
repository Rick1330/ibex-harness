"""PolicySnapshot evaluator tests: fail-closed, bindings, escalation, descriptor change."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from authclient.policy_snapshot import (
    PolicySnapshotDeniedError,
    PolicySnapshotUnavailableError,
)
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from mcp_gateway import (
    BitmapPolicyEvaluator,
    GatewayPrincipal,
    PolicyDecision,
    PolicyUnavailableError,
    Scope,
)

import app.policy_keys
import app.policy_snapshot
from app.access_token import get_access_token, set_access_token
from app.policy import (
    POLICY_SOURCE_SNAPSHOT,
    PolicySnapshotPolicyEvaluator,
    build_policy_evaluator,
)
from app.policy_snapshot import (
    PolicyKeySet,
    PolicySnapshotEnvelope,
    PolicySnapshotMalformedError,
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
    build_policy_snapshot_verifier,
    parse_policy_key_set_json,
    parse_public_key_pem,
)
from app.principal import get_principal
from app.tools import build_registry
from tests.fixtures import AGENT, ORG, ORG_B, STATIC_PRINCIPALS, TOKEN_A, make_settings
from tests.policy_snapshot_support import (
    TEST_KEY_ID,
    StaticSnapshotFetcher,
    envelope_for_principal,
    public_keys_json,
    sign_claims,
    signed_claims,
)

SUBJECT_A = "user-a"

# Static throwaway 1024-bit RSA fixtures: they must be rejected by the RSA
# floor and are never used for signing.
WEAK_RSA_PUBLIC_PEM_1024 = """-----BEGIN PUBLIC KEY-----
MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDeHThqegKMIOokjuOfBlVDd9+U
7gR4P5hxmFzy/Q53J0wTto4Vt1RrVpKGDeeuWH9mQJ3oFpt2FmpJBxMRK2pzslzI
J3EJ773R2VFD93lXTIHM48LsD45LFGEaHED1hQS2+2jUVQ/1o60I8yNm+nzAQ/Lt
Dg+xR7N8AZHJ2vzGmQIDAQAB
-----END PUBLIC KEY-----
"""

WEAK_RSA_CERT_PEM_1024 = """-----BEGIN CERTIFICATE-----
MIIBqjCCAROgAwIBAgIBAzANBgkqhkiG9w0BAQsFADAbMRkwFwYDVQQDDBBpYmV4
LXBvbGljeS13ZWFrMB4XDTI2MDEwMTAwMDAwMFoXDTI3MDEwMTAwMDAwMFowGzEZ
MBcGA1UEAwwQaWJleC1wb2xpY3ktd2VhazCBnzANBgkqhkiG9w0BAQEFAAOBjQAw
gYkCgYEA3h04anoCjCDqJI7jnwZVQ3fflO4EeD+YcZhc8v0OdydME7aOFbdUa1aS
hg3nrlh/ZkCd6BabdhZqSQcTEStqc7JcyCdxCe+90dlRQ/d5V0yBzOPC7A+OSxRh
GhxA9YUEtvto1FUP9aOtCPMjZvp8wEPy7Q4PsUezfAGRydr8xpkCAwEAATANBgkq
hkiG9w0BAQsFAAOBgQCLSQK0HRTA6qIaeTH4ahU0ODclcfprBUjXaaO7f7obbKYl
UsDvBge8E4aruxV8MbEhtKgz9JP1IE5oxL1EFpeDuJLZU8Se3eBimo2DUnwGcEuS
AoUMBSIMggbHCaPuWQQw4xEdn8YyilDAXvEi/ggWuwe1tmI8MHpzH7nuJZ0nFg==
-----END CERTIFICATE-----
"""


@pytest.fixture(autouse=True)
def _token_context() -> None:
    set_access_token(TOKEN_A)
    yield
    set_access_token(None)


def _spec(name: str = "session.get"):
    spec = build_registry().get(name)
    assert spec is not None
    return spec


def _principal(**overrides: object) -> GatewayPrincipal:
    values: dict[str, object] = {
        "org_id": ORG,
        "permissions": STATIC_PRINCIPALS[TOKEN_A].permissions,
        "agent_id": AGENT,
        "principal_id": SUBJECT_A,
        "token_id": "token-a",
    }
    values.update(overrides)
    return GatewayPrincipal(**values)  # type: ignore[arg-type]


def _verifier(**overrides: object) -> PolicySnapshotVerifier:
    config: dict[str, object] = {
        "keys": parse_policy_key_set_json(public_keys_json()),
    }
    config.update(overrides)
    return PolicySnapshotVerifier(PolicySnapshotVerifierConfig(**config))  # type: ignore[arg-type]


def _evaluator(
    fetcher: StaticSnapshotFetcher,
    *,
    verifier: PolicySnapshotVerifier | None = None,
    max_cache_entries: int = 256,
) -> PolicySnapshotPolicyEvaluator:
    return PolicySnapshotPolicyEvaluator(
        verifier=verifier or _verifier(),
        fetcher=fetcher,
        max_cache_entries=max_cache_entries,
    )


def test_policy_keys_reject_weak_rsa_key() -> None:
    # Static throwaway 1024-bit fixture: asserts the verifier-side RSA floor.
    weak_pem = WEAK_RSA_PUBLIC_PEM_1024
    weak_cert_pem = WEAK_RSA_CERT_PEM_1024
    weak_public = serialization.load_pem_public_key(weak_pem.encode("ascii"))
    with pytest.raises(ValueError, match="too weak"):
        parse_public_key_pem(weak_pem)
    with pytest.raises(ValueError, match="too weak"):
        parse_public_key_pem(weak_cert_pem)
    with pytest.raises(ValueError, match="is invalid"):
        parse_policy_key_set_json(json.dumps({"v1": weak_pem}))
    with pytest.raises(ValueError, match="is invalid"):
        parse_policy_key_set_json(json.dumps({"v1": weak_cert_pem}))
    with pytest.raises(ValueError, match="too weak"):
        PolicyKeySet({"v1": weak_public})
    ec_public = ec.generate_private_key(ec.SECP384R1()).public_key()
    with pytest.raises(TypeError, match="not an RSA public key"):
        PolicyKeySet({"v1": ec_public})  # type: ignore[dict-item]


def test_parse_public_key_pem_rejects_non_rsa() -> None:
    ec_key = ec.generate_private_key(ec.SECP384R1())
    ec_pem = ec_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    with pytest.raises(TypeError, match="not RSA"):
        parse_public_key_pem(ec_pem)


def test_policy_key_set_and_verifier_builder_validation() -> None:
    rsa_key = parse_public_key_pem(json.loads(public_keys_json())[TEST_KEY_ID])
    with pytest.raises(ValueError, match="must not be empty"):
        PolicyKeySet({})
    with pytest.raises(ValueError, match="not valid text"):
        PolicyKeySet({"\ud800": rsa_key})
    with pytest.raises(ValueError, match="IBEX_MCP_OPERATOR_POLICY|policy snapshot"):
        build_policy_snapshot_verifier("{bad")


def test_unsupported_key_algorithm_maps_to_value_error(monkeypatch) -> None:
    def fail_load(*_args: object, **_kwargs: object) -> object:
        raise UnsupportedAlgorithm("unsupported key algorithm")

    monkeypatch.setattr(app.policy_keys.serialization, "load_pem_public_key", fail_load)
    monkeypatch.setattr(app.policy_keys, "load_pem_x509_certificate", fail_load)
    valid_pem = json.loads(public_keys_json())[TEST_KEY_ID]
    with pytest.raises(ValueError):
        parse_public_key_pem(valid_pem)
    with pytest.raises(ValueError):
        parse_policy_key_set_json(public_keys_json())


def test_policy_key_error_messages_exclude_key_material() -> None:
    # Static throwaway 1024-bit fixture: asserts the verifier-side RSA floor.
    weak_pem = WEAK_RSA_PUBLIC_PEM_1024
    ec_key = ec.generate_private_key(ec.SECP384R1())
    ec_pem = ec_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")

    with pytest.raises(ValueError) as weak_exc:
        parse_public_key_pem(weak_pem)
    with pytest.raises(ValueError) as weak_json_exc:
        parse_policy_key_set_json(json.dumps({"v1": weak_pem}))
    with pytest.raises(TypeError) as non_rsa_exc:
        parse_public_key_pem(ec_pem)

    for exc, pem in (
        (weak_exc.value, weak_pem),
        (weak_json_exc.value, weak_pem),
        (non_rsa_exc.value, ec_pem),
    ):
        message = str(exc)
        assert "BEGIN" not in message
        assert "END" not in message
        assert pem.splitlines()[1] not in message


async def test_policy_snapshot_allows_and_reports_linkage() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    result = await _evaluator(fetcher).evaluate(principal, _spec())
    assert result.decision is PolicyDecision.ALLOW
    assert result.scope_satisfied is True
    assert result.policy_source == POLICY_SOURCE_SNAPSHOT
    assert result.snapshot_id
    assert len(result.snapshot_digest) == 64
    assert result.policy_epoch == 1
    assert fetcher.calls == [(TOKEN_A, str(AGENT))]


async def test_snapshot_is_the_authority_when_it_narrows_token_permissions() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(p, agent, permissions=0),
    )
    result = await _evaluator(fetcher).evaluate(principal, _spec())
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "missing required scope operator.read"
    assert result.scope_satisfied is False
    assert result.snapshot_id
    assert len(result.snapshot_digest) == 64
    assert result.policy_epoch == 1


async def test_snapshot_cannot_widen_token_permissions() -> None:
    principal = _principal(permissions=0)
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            p, agent, permissions=p.permissions | (1 << 19)
        ),
    )
    result = await _evaluator(fetcher).evaluate(principal, _spec())
    assert result.decision is PolicyDecision.DENY
    assert "widens caller permissions" in result.reason
    assert result.snapshot_id
    assert len(result.snapshot_digest) == 64
    assert result.policy_epoch == 1


async def test_cross_tenant_org_mismatch_denies_without_leaking_ids() -> None:
    principal = _principal(org_id=ORG)
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            GatewayPrincipal(org_id=ORG_B, permissions=p.permissions, principal_id=SUBJECT_A),
            agent,
        ),
    )
    result = await _evaluator(fetcher).evaluate(principal, _spec())
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "policy snapshot org mismatch"
    assert str(ORG_B) not in result.reason


async def test_agent_and_subject_bindings_are_enforced() -> None:
    principal = _principal()
    wrong_agent = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, _agent, p: envelope_for_principal(p, "some-other-agent"),
    )
    denied = await _evaluator(wrong_agent).evaluate(principal, _spec())
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "policy snapshot agent mismatch"

    wrong_subject = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            GatewayPrincipal(
                org_id=p.org_id,
                permissions=p.permissions,
                principal_id="user-other",
            ),
            agent,
        ),
    )
    denied = await _evaluator(wrong_subject).evaluate(principal, _spec())
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "policy snapshot subject mismatch"


async def test_org_scoped_principal_binds_empty_agent_and_token_id_subject() -> None:
    principal = _principal(agent_id=None, principal_id=None, token_id="token-a")
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    result = await _evaluator(fetcher).evaluate(principal, _spec())
    assert result.decision is PolicyDecision.ALLOW
    assert fetcher.calls == [(TOKEN_A, "")]


async def test_expired_revoked_and_unknown_key_snapshots_deny() -> None:
    principal = _principal()
    expired_fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            p, agent, issued_at=int((datetime.now(UTC) - timedelta(minutes=5)).timestamp())
        ),
    )
    denied = await _evaluator(expired_fetcher).evaluate(principal, _spec())
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "policy snapshot expired or stale"

    revoked = _evaluator(
        StaticSnapshotFetcher({TOKEN_A: principal}),
        verifier=_verifier(revoked_key_ids=(TEST_KEY_ID,)),
    )
    denied = await revoked.evaluate(principal, _spec())
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "policy snapshot key revoked"

    unknown_fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: sign_claims(
            signed_claims(
                org_id=str(p.org_id),
                subject_id=SUBJECT_A,
                agent_id=agent,
                permissions=p.permissions,
                issued_at=int(datetime.now(UTC).timestamp()),
                expires_at=int(datetime.now(UTC).timestamp()) + 60,
            ),
            key_id="unknown-key",
        ),
    )
    denied = await _evaluator(unknown_fetcher).evaluate(principal, _spec())
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "policy snapshot key unknown"


async def test_issuance_denied_denies_and_outage_is_policy_unavailable() -> None:
    principal = _principal()
    denied_fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal}, error=PolicySnapshotDeniedError()
    )
    result = await _evaluator(denied_fetcher).evaluate(principal, _spec())
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "policy snapshot issuance denied"

    down_fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal}, error=PolicySnapshotUnavailableError()
    )
    down_evaluator = _evaluator(down_fetcher)
    session_spec = _spec()
    with pytest.raises(PolicyUnavailableError):
        await down_evaluator.evaluate(principal, session_spec)


async def test_missing_request_token_fails_closed_as_policy_unavailable() -> None:
    principal = _principal()
    set_access_token(None)
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher)
    session_spec = _spec()
    with pytest.raises(PolicyUnavailableError):
        await evaluator.evaluate(principal, session_spec)
    assert fetcher.calls == []
    assert get_access_token() is None


async def test_non_read_only_spec_denied_without_issuance() -> None:
    class _WriteSpec:
        name = "write.tool"
        role = "write"

    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    result = await _evaluator(fetcher).evaluate(principal, _WriteSpec())  # type: ignore[arg-type]
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "non-read-only tool cannot be authorized"
    assert fetcher.calls == []


async def test_same_descriptor_reuses_cached_snapshot_after_reverification() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher)
    first = await evaluator.evaluate(principal, _spec())
    second = await evaluator.evaluate(principal, _spec())
    assert first.decision is second.decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 1


async def test_descriptor_change_forces_a_fresh_snapshot_before_use() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher)
    original = _spec()
    changed = replace(original, description="changed descriptor description")

    assert (await evaluator.evaluate(principal, original)).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 1
    assert (await evaluator.evaluate(principal, changed)).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 2
    assert (await evaluator.evaluate(principal, changed)).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 2
    # Reverting the descriptor is another change: the earlier cached envelope
    # for that tool was purged, so policy is re-checked again.
    assert (await evaluator.evaluate(principal, original)).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 3


async def test_changed_descriptor_is_denied_when_new_scope_is_not_granted() -> None:
    principal = _principal(permissions=1 << 19)
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher)
    original = _spec()
    changed_scope = replace(original, scope=Scope.RUNS_READ)

    assert (await evaluator.evaluate(principal, original)).decision is PolicyDecision.ALLOW
    denied = await evaluator.evaluate(principal, changed_scope)
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "missing required scope runs.read"
    assert len(fetcher.calls) == 2
    # A repeated denied descriptor uses the cached verified snapshot (scope is
    # still re-checked) instead of re-issuing on every call.
    repeated = await evaluator.evaluate(principal, changed_scope)
    assert repeated.decision is PolicyDecision.DENY
    assert len(fetcher.calls) == 2


async def test_missing_request_token_on_cache_hit_still_fails_closed() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher)
    session_spec = _spec()
    assert (await evaluator.evaluate(principal, session_spec)).decision is PolicyDecision.ALLOW
    set_access_token(None)
    with pytest.raises(PolicyUnavailableError):
        await evaluator.evaluate(principal, session_spec)
    assert len(fetcher.calls) == 1


async def test_cache_hit_reverifies_freshness_and_reissues_when_stale() -> None:
    principal = _principal()
    clock = [int(datetime.now(UTC).timestamp())]
    verifier = _verifier(
        clock=lambda: datetime.fromtimestamp(clock[0], tz=UTC),
    )
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            p, agent, issued_at=clock[0], ttl_seconds=60
        ),
    )
    evaluator = _evaluator(fetcher, verifier=verifier)
    assert (await evaluator.evaluate(principal, _spec())).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 1
    clock[0] += 120
    assert (await evaluator.evaluate(principal, _spec())).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 2


async def test_cache_hit_with_only_expired_snapshot_denies() -> None:
    principal = _principal()
    clock = [int(datetime.now(UTC).timestamp())]
    verifier = _verifier(
        clock=lambda: datetime.fromtimestamp(clock[0], tz=UTC),
    )
    stale_issue = clock[0]
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            p, agent, issued_at=stale_issue, ttl_seconds=60
        ),
    )
    evaluator = _evaluator(fetcher, verifier=verifier)
    assert (await evaluator.evaluate(principal, _spec())).decision is PolicyDecision.ALLOW
    clock[0] += 120
    denied = await evaluator.evaluate(principal, _spec())
    assert denied.decision is PolicyDecision.DENY
    assert denied.reason == "policy snapshot expired or stale"
    assert len(fetcher.calls) == 2


async def test_cache_is_isolated_across_tenants_on_one_evaluator() -> None:
    principal_a = _principal()
    principal_b = _principal(
        org_id=ORG_B,
        principal_id="user-b",
        token_id="token-b",
    )
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal_a, "tok-org-b": principal_b}
    )
    evaluator = _evaluator(fetcher)
    set_access_token("tok-org-b")
    try:
        denied_for_a = await evaluator.evaluate(principal_a, _spec())
        assert denied_for_a.decision is PolicyDecision.DENY
        allowed_b = await evaluator.evaluate(principal_b, _spec())
        assert allowed_b.decision is PolicyDecision.ALLOW
        set_access_token(TOKEN_A)
        allowed_a = await evaluator.evaluate(principal_a, _spec())
        assert allowed_a.decision is PolicyDecision.ALLOW
    finally:
        set_access_token(TOKEN_A)
    assert len(fetcher.calls) == 3


class _CaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


async def test_policy_denial_logs_do_not_include_the_bearer_token() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher(
        {TOKEN_A: principal},
        mint=lambda _token, agent, p: envelope_for_principal(
            p, agent, issued_at=int((datetime.now(UTC) - timedelta(minutes=5)).timestamp())
        ),
    )
    logger = logging.getLogger("app.policy")
    handler = _CaptureHandler()
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.propagate = False
    try:
        denied = await _evaluator(fetcher).evaluate(principal, _spec())
    finally:
        logger.removeHandler(handler)
        logger.propagate = previous_propagate
    assert denied.decision is PolicyDecision.DENY
    messages = "\n".join(record.getMessage() for record in handler.records)
    assert "mcp_operator_policy_snapshot_denied" in messages
    assert str(ORG) in messages
    assert TOKEN_A not in messages


async def test_policy_snapshot_cache_records_hit_and_miss_metrics() -> None:
    from prometheus_client import REGISTRY

    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher)
    name = "ibex_mcp_operator_policy_snapshot_cache_total"
    miss_before = REGISTRY.get_sample_value(name, {"result": "miss"}) or 0.0
    hit_before = REGISTRY.get_sample_value(name, {"result": "hit"}) or 0.0
    assert (await evaluator.evaluate(principal, _spec())).decision is PolicyDecision.ALLOW
    assert (await evaluator.evaluate(principal, _spec())).decision is PolicyDecision.ALLOW
    assert (REGISTRY.get_sample_value(name, {"result": "miss"}) or 0.0) == miss_before + 1
    assert (REGISTRY.get_sample_value(name, {"result": "hit"}) or 0.0) == hit_before + 1


async def test_snapshot_cache_is_bounded() -> None:
    principal = _principal()
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal})
    evaluator = _evaluator(fetcher, max_cache_entries=1)
    first = _spec("session.get")
    second = _spec("budget.get")
    assert (await evaluator.evaluate(principal, first)).decision is PolicyDecision.ALLOW
    assert (await evaluator.evaluate(principal, second)).decision is PolicyDecision.ALLOW
    assert (await evaluator.evaluate(principal, first)).decision is PolicyDecision.ALLOW
    assert len(fetcher.calls) == 3


def test_build_policy_evaluator_selects_by_profile_configuration() -> None:
    fetcher = StaticSnapshotFetcher(dict(STATIC_PRINCIPALS))
    dev_no_keys = make_settings()
    assert isinstance(build_policy_evaluator(dev_no_keys, None), BitmapPolicyEvaluator)

    dev_with_keys = make_settings(policy_public_keys=public_keys_json())
    snapshot = build_policy_evaluator(dev_with_keys, fetcher)
    assert isinstance(snapshot, PolicySnapshotPolicyEvaluator)

    staging = make_settings(
        env="staging",
        redis_url="redis://redis:6379/0",
        auth_grpc_ca_file="/etc/ibex/auth-grpc-ca.pem",
    )
    assert isinstance(build_policy_evaluator(staging, fetcher), PolicySnapshotPolicyEvaluator)
    with pytest.raises(RuntimeError, match="fetcher is required"):
        build_policy_evaluator(dev_with_keys, None)


def test_middleware_binds_and_clears_the_access_token_with_the_principal() -> None:
    from app.middleware import BearerAuthConfig, _shared_config

    shared = _shared_config(BearerAuthConfig(settings=make_settings(), get_validator=lambda: None))
    principal = _principal()
    shared.bind_principal("tok-request-secret", principal)
    try:
        assert get_access_token() == "tok-request-secret"
        assert get_principal() == principal
    finally:
        shared.clear_principal()
    assert get_access_token() is None
    assert get_principal() is None


def test_policy_snapshot_envelope_bytes_and_clock_types(monkeypatch) -> None:
    wire = sign_claims(
        signed_claims(
            org_id=str(ORG), subject_id=SUBJECT_A, agent_id="", permissions=0
        )
    )
    envelope = PolicySnapshotEnvelope(
        algorithm=wire.algorithm,
        key_id=wire.key_id,
        payload=wire.payload,
        signature=wire.signature,
    )
    verifier = _verifier()
    expected = {
        "expected_org_id": str(ORG),
        "expected_agent_id": "",
        "expected_subject_id": SUBJECT_A,
    }
    claims = verifier.verify(envelope, **expected)
    assert claims.org_id == str(ORG)
    assert claims.subject_id == SUBJECT_A

    for field in ("payload", "signature"):
        for bad_value in ("not-bytes", 123, None, ["not", "bytes"]):
            bad = replace(envelope, **{field: bad_value})  # type: ignore[arg-type]
            with pytest.raises(PolicySnapshotMalformedError):
                verifier.verify(bad, **expected)

    for wrapper in (bytearray, memoryview):
        accepted = replace(
            envelope,
            payload=wrapper(envelope.payload),  # type: ignore[arg-type]
            signature=wrapper(envelope.signature),  # type: ignore[arg-type]
        )
        accepted_claims = verifier.verify(accepted, **expected)
        assert accepted_claims.org_id == str(ORG)
        assert accepted_claims.subject_id == SUBJECT_A

    released = memoryview(bytearray(b"x"))
    released.release()
    for field in ("payload", "signature"):
        bad = replace(envelope, **{field: released})  # type: ignore[arg-type]
        with pytest.raises(PolicySnapshotMalformedError):
            verifier.verify(bad, **expected)

    oversized_payload = replace(envelope, payload=bytearray(b"x" * 20000))
    with pytest.raises(PolicySnapshotMalformedError):
        verifier.verify(oversized_payload, **expected)  # type: ignore[arg-type]
    oversized_signature = memoryview(b"x" * 2000)
    try:
        bad_signature = replace(envelope, signature=oversized_signature)
        with pytest.raises(PolicySnapshotMalformedError):
            verifier.verify(bad_signature, **expected)  # type: ignore[arg-type]
    finally:
        oversized_signature.release()

    lying_bytes = type(
        "LyingBytes",
        (bytes,),
        {
            "__len__": lambda self: 1,
            "__ne__": lambda self, other: False,
        },
    )
    oversized_lying_payload = replace(
        envelope, payload=lying_bytes(b"x" * 20000)
    )
    with pytest.raises(PolicySnapshotMalformedError):
        verifier.verify(oversized_lying_payload, **expected)
    oversized_lying_signature = replace(
        envelope, signature=lying_bytes(b"x" * 2000)
    )
    with pytest.raises(PolicySnapshotMalformedError):
        verifier.verify(oversized_lying_signature, **expected)
    lying = replace(
        envelope,
        payload=lying_bytes(envelope.payload),
        signature=lying_bytes(envelope.signature),
    )
    lying_claims = verifier.verify(lying, **expected)
    assert lying_claims.org_id == str(ORG)
    assert lying_claims.subject_id == SUBJECT_A

    with monkeypatch.context() as m:
        m.setattr(
            app.policy_snapshot,
            "memoryview",
            Mock(side_effect=BufferError("boom")),
            raising=False,
        )
        with pytest.raises(PolicySnapshotMalformedError):
            verifier.verify(
                replace(envelope, payload=bytearray(b"x")), **expected
            )  # type: ignore[arg-type]

    bad_clock_config = PolicySnapshotVerifierConfig(
        keys=parse_policy_key_set_json(public_keys_json()),
        clock="not-callable",  # type: ignore[arg-type]
    )
    with pytest.raises(TypeError, match="callable"):
        PolicySnapshotVerifier(bad_clock_config)
