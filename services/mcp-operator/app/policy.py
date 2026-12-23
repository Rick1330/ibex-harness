"""Policy evaluators for the operator gateway (PolicySnapshot-backed).

``PolicySnapshotPolicyEvaluator`` delegates authorization to an AuthService-issued
``policy-snapshot.v1`` envelope verified against the AuthService policy-signing
key set. The verified snapshot must bind the same org, subject, and agent as the
validated token, must not widen the token's permissions, and must grant the
tool's typed scope. Any verification failure denies; issuance or transport
failure maps to ``policy_unavailable``. Development-only builds without policy
keys keep the bitmap evaluator; protected profiles require keys at startup.

Descriptor-change re-verification: a cached verified envelope is bound to the
tool name and its current canonical descriptor hash. When a tool's descriptor
hash changes, its cached envelopes are purged and a fresh snapshot is issued and
verified against policy before the changed descriptor can be used. Freshness and
signature are re-verified on every call, including cache hits.
"""

from __future__ import annotations

import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from authclient.policy_snapshot import (
    PolicySnapshotDeniedError,
    PolicySnapshotEnvelopeWire,
    PolicySnapshotError,
)
from mcp_gateway import (
    BitmapPolicyEvaluator,
    GatewayPrincipal,
    PolicyDecision,
    PolicyEvaluator,
    PolicyResult,
    PolicyUnavailableError,
    ToolSpec,
    descriptor_hash,
    scope_granted,
)
from opentelemetry.trace import Status, StatusCode

from app.access_token import require_access_token
from app.config import Settings
from app.dependency_metrics import (
    POLICY_SNAPSHOT_CACHE,
    POLICY_SNAPSHOT_DURATION,
    POLICY_SNAPSHOT_ERRORS,
)
from app.errors import AuthFailedError
from app.policy_snapshot import (
    PolicySnapshotClaims,
    PolicySnapshotEnvelope,
    PolicySnapshotVerificationError,
    PolicySnapshotVerifier,
    build_policy_snapshot_verifier,
)
from app.tracing import get_tracer

logger = logging.getLogger(__name__)

POLICY_SOURCE_SNAPSHOT = "policy_snapshot"
_MAX_CACHE_ENTRIES = 256


class SnapshotFetcher(Protocol):
    """AuthService.IssuePolicySnapshot client (never logs the bearer token)."""

    async def issue(self, bearer: str, agent_id: str) -> PolicySnapshotEnvelopeWire: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class _SnapshotCacheKey:
    org_id: UUID
    principal_id: str
    token_id: str
    agent_id: UUID | None
    permissions: int
    tool_name: str
    descriptor_hash: str


@dataclass(frozen=True, slots=True)
class _ResolvedClaims:
    claims: PolicySnapshotClaims | None = None
    deny_reason: str = ""


@dataclass(frozen=True, slots=True)
class _Evaluation:
    key: _SnapshotCacheKey
    token: str
    agent_id: str
    principal: GatewayPrincipal
    subject_id: str


class PolicySnapshotPolicyEvaluator:
    """Authorize a tool call from a verified AuthService PolicySnapshot."""

    def __init__(
        self,
        *,
        verifier: PolicySnapshotVerifier,
        fetcher: SnapshotFetcher,
        token_provider: Callable[[], str] = require_access_token,
        max_cache_entries: int = _MAX_CACHE_ENTRIES,
    ) -> None:
        if max_cache_entries < 1:
            raise ValueError("max_cache_entries must be >= 1")
        self._verifier = verifier
        self._fetcher = fetcher
        self._token_provider = token_provider
        self._max_cache_entries = max_cache_entries
        self._cache: OrderedDict[_SnapshotCacheKey, PolicySnapshotEnvelope] = OrderedDict()
        self._observed_descriptors: dict[str, str] = {}

    async def evaluate(self, principal: GatewayPrincipal, spec: ToolSpec) -> PolicyResult:
        if spec.role != "read_only":
            return _deny("non-read-only tool cannot be authorized")
        current_hash = descriptor_hash(spec)
        self._note_descriptor(spec.name, current_hash, principal.org_id)
        token = self._bearer_token()
        agent_id = str(principal.agent_id) if principal.agent_id is not None else ""
        subject_id = _caller_subject(principal)
        key = _SnapshotCacheKey(
            org_id=principal.org_id,
            principal_id=principal.principal_id or "",
            token_id=principal.token_id or "",
            agent_id=principal.agent_id,
            permissions=principal.permissions,
            tool_name=spec.name,
            descriptor_hash=current_hash,
        )
        evaluation = _Evaluation(
            key=key,
            token=token,
            agent_id=agent_id,
            principal=principal,
            subject_id=subject_id,
        )
        resolved = await self._resolve_claims(evaluation)
        if resolved.claims is None:
            return _deny(resolved.deny_reason)
        return self._authorize(principal, spec, resolved.claims)

    def _authorize(
        self,
        principal: GatewayPrincipal,
        spec: ToolSpec,
        claims: PolicySnapshotClaims,
    ) -> PolicyResult:
        if claims.permissions & ~principal.permissions:
            return _deny("policy snapshot widens caller permissions", claims)
        if not scope_granted(claims.permissions, spec.scope):
            return _deny(f"missing required scope {spec.scope.value}", claims)
        return PolicyResult(
            decision=PolicyDecision.ALLOW,
            reason="policy snapshot scope satisfied",
            scope_satisfied=True,
            policy_source=POLICY_SOURCE_SNAPSHOT,
            snapshot_id=claims.snapshot_id,
            snapshot_digest=claims.digest,
            policy_epoch=claims.epoch,
        )

    def _bearer_token(self) -> str:
        try:
            return self._token_provider()
        except AuthFailedError as exc:
            raise PolicyUnavailableError("policy snapshot bearer token unavailable") from exc

    async def _resolve_claims(self, evaluation: _Evaluation) -> _ResolvedClaims:
        cached = self._cache.get(evaluation.key)
        if cached is None:
            POLICY_SNAPSHOT_CACHE.labels(result="miss").inc()
            return await self._issue_and_verify(evaluation)
        cached_claims = self._verify_cached(cached, evaluation)
        if cached_claims is not None:
            POLICY_SNAPSHOT_CACHE.labels(result="hit").inc()
            return _ResolvedClaims(claims=cached_claims)
        POLICY_SNAPSHOT_CACHE.labels(result="invalid").inc()
        return await self._issue_and_verify(evaluation)

    async def _issue_snapshot(self, evaluation: _Evaluation) -> PolicySnapshotEnvelopeWire:
        started = time.perf_counter()
        with get_tracer().start_as_current_span(
            "auth.policy_snapshot.issue",
            attributes={
                "mcp.tool": evaluation.key.tool_name,
                "mcp.org_id": str(evaluation.principal.org_id),
            },
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                return await self._fetcher.issue(evaluation.token, evaluation.agent_id)
            except Exception as exc:
                POLICY_SNAPSHOT_ERRORS.inc()
                span.set_attribute("policy.snapshot.error", type(exc).__name__)
                span.set_status(Status(StatusCode.ERROR))
                raise
            finally:
                POLICY_SNAPSHOT_DURATION.observe(time.perf_counter() - started)

    def _verify_cached(
        self,
        envelope: PolicySnapshotEnvelope,
        evaluation: _Evaluation,
    ) -> PolicySnapshotClaims | None:
        try:
            claims = self._verify(envelope, evaluation)
        except PolicySnapshotVerificationError as exc:
            logger.info(
                "mcp_operator_policy_snapshot_cache_invalid reason=%s org_id=%s",
                exc.code,
                evaluation.principal.org_id,
            )
            self._cache.pop(evaluation.key, None)
            return None
        self._cache.move_to_end(evaluation.key)
        return claims

    async def _issue_and_verify(self, evaluation: _Evaluation) -> _ResolvedClaims:
        try:
            wire = await self._issue_snapshot(evaluation)
        except PolicySnapshotDeniedError:
            return _ResolvedClaims(deny_reason="policy snapshot issuance denied")
        except PolicySnapshotError as exc:
            raise PolicyUnavailableError("policy snapshot unavailable") from exc
        envelope = _envelope_from_wire(wire)
        try:
            claims = self._verify(envelope, evaluation)
        except PolicySnapshotVerificationError as exc:
            logger.warning(
                "mcp_operator_policy_snapshot_denied tool=%s org_id=%s reason=%s",
                evaluation.key.tool_name,
                evaluation.key.org_id,
                exc.code,
            )
            return _ResolvedClaims(deny_reason=exc.reason)
        self._remember(evaluation.key, envelope)
        return _ResolvedClaims(claims=claims)

    def _verify(
        self,
        envelope: PolicySnapshotEnvelope,
        evaluation: _Evaluation,
    ) -> PolicySnapshotClaims:
        return self._verifier.verify(
            envelope,
            expected_org_id=str(evaluation.principal.org_id),
            expected_agent_id=evaluation.agent_id,
            expected_subject_id=evaluation.subject_id,
        )

    def _remember(self, key: _SnapshotCacheKey, envelope: PolicySnapshotEnvelope) -> None:
        self._cache[key] = envelope
        self._cache.move_to_end(key)
        while len(self._cache) > self._max_cache_entries:
            self._cache.popitem(last=False)

    def _note_descriptor(self, tool_name: str, current_hash: str, org_id: UUID) -> None:
        previous = self._observed_descriptors.get(tool_name)
        if previous == current_hash:
            return
        if previous is not None:
            self._purge_tool(tool_name)
            logger.info(
                "mcp_operator_descriptor_change_reverification tool=%s org_id=%s",
                tool_name,
                org_id,
            )
        self._observed_descriptors[tool_name] = current_hash

    def _purge_tool(self, tool_name: str) -> None:
        stale = [key for key in self._cache if key.tool_name == tool_name]
        for key in stale:
            self._cache.pop(key, None)


def _envelope_from_wire(wire: PolicySnapshotEnvelopeWire) -> PolicySnapshotEnvelope:
    return PolicySnapshotEnvelope(
        algorithm=wire.algorithm,
        key_id=wire.key_id,
        payload=wire.payload,
        signature=wire.signature,
    )


def _caller_subject(principal: GatewayPrincipal) -> str:
    if principal.principal_id:
        return principal.principal_id
    return principal.token_id or ""


def _deny(reason: str, claims: PolicySnapshotClaims | None = None) -> PolicyResult:
    if claims is None:
        return PolicyResult(
            decision=PolicyDecision.DENY,
            reason=reason,
            scope_satisfied=False,
            policy_source=POLICY_SOURCE_SNAPSHOT,
        )
    return PolicyResult(
        decision=PolicyDecision.DENY,
        reason=reason,
        scope_satisfied=False,
        policy_source=POLICY_SOURCE_SNAPSHOT,
        snapshot_id=claims.snapshot_id,
        snapshot_digest=claims.digest,
        policy_epoch=claims.epoch,
    )


def build_policy_evaluator(cfg: Settings, fetcher: SnapshotFetcher | None) -> PolicyEvaluator:
    """Select the evaluator for this profile. Protected profiles require keys."""
    keys_json = cfg.policy_public_keys.strip()
    if not keys_json:
        if cfg.protected_profile:
            raise ValueError(
                "IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS is required in protected profiles"
            )
        logger.info("policy snapshot keys unset; development bitmap evaluator active")
        return BitmapPolicyEvaluator()
    try:
        verifier = build_policy_snapshot_verifier(
            keys_json,
            revoked_key_ids=cfg.policy_revoked_key_id_list,
            min_epoch=cfg.policy_min_epoch,
        )
    except ValueError as exc:
        raise ValueError(f"IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS: {exc}") from exc
    if fetcher is None:
        raise RuntimeError("policy snapshot fetcher is required when policy keys are configured")
    logger.info(
        "policy snapshot evaluator configured keys=%d min_epoch=%d",
        verifier.key_count,
        verifier.min_epoch,
    )
    return PolicySnapshotPolicyEvaluator(verifier=verifier, fetcher=fetcher)


__all__ = [
    "POLICY_SOURCE_SNAPSHOT",
    "PolicySnapshotPolicyEvaluator",
    "SnapshotFetcher",
    "build_policy_evaluator",
]
