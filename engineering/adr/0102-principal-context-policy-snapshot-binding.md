---
title: "ADR-0102: Bind context assembly to the AuthService-signed policy snapshot"
description: "Architecture decision record 0102: propagate the verified policy-snapshot.v1 envelope from proxy to context assembly as the signed principal binding instead of adding a second PrincipalContextProof contract."
adrId: "0102"
status: "Proposed"
date: "2026-12-23"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Proposed" date="2026-12-23" id="0102"}
::

# ADR-0102: Bind context assembly to the AuthService-signed policy snapshot

- **Status:** Proposed
- **Date:** 2026-12-23
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Depends on:** [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md),
  [ADR-0096](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0096-context-grpc-caller-authentication.md),
  [ADR-0097](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0097-v1-supported-profile.md)
- **Numbering note:** ADR-0101 is the GAP-006 worker usage-export outbox record merged on `main`;
  this record follows it as ADR-0102.

## Context

ADR-0096 authenticated `ContextAssemblyService` callers with a shared service token and required
`AssembleContextRequest.principal_context`. That closed unauthenticated reachability, but
`PrincipalContext` is caller-asserted and unsigned, so a token holder could still assert any org,
agent, or subject. `PrincipalContextProof` exists in the proto as a unimplemented placeholder;
adding a second signing format would duplicate the keyset, rotation, digest, epoch, and freshness
work already accepted for `policy-snapshot.v1`.

AuthService already mints immutable `policy-snapshot.v1` envelopes for the proxy. The envelope is
signed RS256 by a dedicated policy-signing keyset over JCS-canonical claims with a claim digest and
explicit key-id, revocation, minimum-epoch, and freshness checks. The proxy verifies it before
protected-route work. The context assembly hop is the next boundary that acts on a tenant and
agent identity, so it needs a cryptographic binding rather than only the shared caller token.

The context service also now has a real container image and a loopback-bound service in the
`v1-single-node` profile. Its undeclared `IBEX_ENV` default was a risk: a deployment could silently
inherit development behavior. Protected profiles need to fail closed on missing verification
configuration, while local development without keys still needs an explicit compatibility path.

## Decision

1. **Reuse the existing signed envelope as the context binding.** `AssembleContextRequest` gains
   additive field 14, `ibex.auth.v1.PolicySnapshotEnvelope policy_snapshot`. No new
   `PrincipalContextProof` signing contract, keyset, or envelope format is introduced.
2. **The proxy retains and forwards the exact verified envelope.** After policy-snapshot
   middleware verifies the envelope, the proxy carries the raw envelope in request context and
   copies it into the outgoing `AssembleContext` request. The proxy does not mint, re-sign, or
   re-canonicalize it. In protected profiles the proxy skips assembly and records its existing
   directive-only fallback if the verified envelope is absent.
3. **Context independently verifies before retrieval.** The context server verifies
   `policy_snapshot` with the configured policy public key set
   (`IBEX_CONTEXT_POLICY_PUBLIC_KEYS` or `IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE`), revoked key ids
   (`IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`), and minimum epoch
   (`IBEX_CONTEXT_POLICY_MIN_EPOCH`). It performs the same RS256, JCS-exact-payload, schema,
   digest, key-id/revocation, epoch, org/agent, and freshness checks as the proxy. The context
   server consumes the same generated `policy_public_keys.json`; no new keyset is generated.
   The operator gateway already verifies the same `policy-snapshot.v1` contract in
   `services/mcp-operator/app/policy_jcs.py`, `policy_keys.py`, and `policy_snapshot.py`. The
   context verifier mirrors the accepted Go `packages/policysnapshot` semantics and the same RFC
   8785 exact-integer claim bound (±(2^53-1)) as that operator verifier; no shared Python policy
   package exists yet, so extracting one is a follow-up refactor rather than a prerequisite here.
4. **Bind the principal fields to verified claims.** On top of the structural checks,
   `principal_context.org_id` and `agent_id` must equal the signed claims; `authz_snapshot_id` and
   `authz_snapshot_digest` must equal the signed `snapshot_id` and `digest`; `permissions` must
   equal the signed bitmap. A user principal binds `principal_id == subject_id`; a service
   principal binds `token_id == subject_id` and `principal_id == agent_id`. `principal_type`,
   `principal_id`, and `token_id` are caller-declared unsigned binding inputs; the signature
   attests only the subject they must match, and `VerifiedPrincipal` does not expose them as
   attested identity. A missing or invalid proof, or any binding mismatch, is `UNAUTHENTICATED`
   before Redis or memory is touched.
5. **Make the deployment profile explicit.** Process startup requires `IBEX_ENV` to be exactly
   `development`, `staging`, or `production`; unset, empty, or unknown values fail closed.
   - `staging` and `production` require a configured key set and
     `IBEX_CONTEXT_POLICY_MIN_EPOCH >= 1`, and every `AssembleContext` call requires a valid signed
     proof.
   - `development` with a key set verifies proofs the same way.
   - `development` with no key set, no revoked ids, and no epoch floor preserves the legacy unsigned
     compatibility path for local callers only. Revocation or a positive epoch floor without keys is
     a startup error.
6. **Keep unsigned fields non-authority.** Correlation and routing fields such as `request_id`,
   `trace_id`, `span_id`, `source`, and caller-supplied selectors remain non-authority whether or not
   a proof is present. The signed binding is the only authority for the principal fields it binds;
   the shared caller token still authenticates the hop.
7. **Keep deployment wiring additive and non-promotional.** `v1-single-node` passes `IBEX_ENV` to
   context, mounts the existing `policy_public_keys.json` secret read-only, sets the epoch floor to
   `1`, and exposes the optional revoked-key list through the profile `.env` and test launcher
   allowlist. This record does not promote any completion-matrix row or ledger status, does not
   close GAP-002, and does not record the owner D6 decision.

## Consequences

**Positive.**

- One signing format and one keyset cover both proxy enforcement and context assembly, so rotation,
  revocation, digest, and epoch semantics stay aligned.
- Context assembly detects a forged, stale, cross-org, cross-agent, revoked-key, or
  below-epoch proof even if the caller token is valid, and the verification runs before any
  directive or memory read.
- Protected profiles fail closed at startup on missing keys, missing epoch floor, or invalid
  profile, instead of silently running the unsigned development behavior.
- Local development remains usable without generating a local keyset, but only when
  `IBEX_ENV=development` is explicit.

**Negative / remaining limitations.**

- The context hop is still loopback-only plaintext with a shared service token; it is not per-user
  authentication and has no TLS.
- A valid envelope can be replayed within its freshness window; the accepted protected-read maximum
  age is 60 seconds with 5 seconds of bounded clock skew and expiry remains authoritative. Replay
  beyond that window, per-user revocation, and token-specific replay defense remain open.
- Revocation and epoch configuration are read at process startup. Changing them requires recreating
  both proxy and context containers; no live key-revocation propagation is claimed.
- `PrincipalContext` itself remains unsigned; only the fields bound by the signed envelope gain
  cryptographic authority. Context does not call AuthService on the hot path and does not fetch a
  fresh snapshot.
- Mixed-version behavior is narrow: an upgraded proxy with an older context server is ignored as an
  additive field; an older proxy with a protected upgraded context server lacks field 14 and is
  rejected. Upgrade the proxy before the context server.
- The owner D6 decision, completion-matrix/ledger promotion, hosted/HA evidence, independent review,
  and the S08 guard limits remain separate post-merge work and stay open.

## References

- `packages/proto/proto/ibex/context/v1/context.proto` (field 14 `policy_snapshot`)
- `packages/policysnapshot/` (claims, envelope, verifier, JCS digest)
- `services/proxy/internal/http/policy_snapshot_middleware.go`,
  `services/proxy/internal/http/contextkeys.go`,
  `services/proxy/internal/http/chat_context_assemble.go`
- `services/context/app/policy_snapshot.py`, `services/context/app/principal.py`,
  `services/context/app/config.py`, `services/context/app/server.py`
- `services/mcp-operator/app/policy_jcs.py`, `services/mcp-operator/app/policy_keys.py`,
  `services/mcp-operator/app/policy_snapshot.py`
- `benchmarks/context/policy_verify_bench.py`
- `services/context/tests/test_policy_verifier.py`,
  `services/context/tests/test_policy_jcs.py`,
  `services/context/tests/test_policy_keys.py`,
  `services/context/tests/test_policy_config.py`,
  `services/context/tests/test_principal_proof.py`,
  `services/context/tests/test_config.py`
- `infra/compose/v1-single-node/compose.yml`, `infra/scripts/w85-tenancy-profile.sh`
- `engineering/architecture-v2/03-contract-registry.md`,
  `engineering/architecture-v2/00-status-and-evidence.md`,
  `engineering/architecture-v2/18-gap-register.md`
