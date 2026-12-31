# `packages/policysnapshot`

Signed `policy-snapshot.v1` envelope contract: JCS-canonical claims, RSA PKCS#1 v1.5 SHA-256 (RS256) signing and fail-closed verification against the AuthService policy-signing key set.

## Contract and ownership

This is a shared package, not a deployable process. It implements the authority accepted in the G0 owner decision record (`engineering/architecture-v2/21-g0-owner-decision-record.md` §2.1-2.2): AuthService is the sole issuer (`services/auth` `IssuePolicySnapshot`) and consumers verify locally before any effect. Entry points: `snapshot.go` (claims, envelope, digest, classification), `issuer.go`, `verifier.go`, `keys.go`.

Safety semantics:

- Authority must be `AuthService`; contract version must be `policy-snapshot.v1`; algorithm must be `RS256`.
- Payload must be JCS-canonical claims JSON; the `digest` field equals SHA-256 (lowercase hex) over the canonical claims with `digest` blanked.
- Keys must be RSA ≥ 2048 bits; key parsing (`ParsePublicKeyPEM`, `ParseKeySetJSON`) and `NewKeySet` reject undersized RSA keys, and `NewKeySet` rejects duplicate normalized (trimmed) key ids. Unknown key ids fail closed with `ErrKeyUnknown`; key rotation works by adding a new id and raising the minimum epoch. Explicitly revoked key ids are supplied through `VerifierConfig.RevokedKeyIDs`, which trims and deduplicates entries and rejects blank entries. The proxy parses `IBEX_PROXY_POLICY_REVOKED_KEY_IDS` as a comma-separated list, trimming entries and dropping empty CSV fields and duplicates; startup validation still rejects a non-empty revoked list when no policy keys are configured. A revoked key is rejected with `ErrKeyRevoked` even when it remains present in the trusted key set with a valid signature. Unknown and revoked key failures share the proxy's existing `403 SNAPSHOT_KEY_UNKNOWN` mapping and `key_unknown` metric label.
- Freshness: accepted age is 30s for mutation/external effects, 60s for protected reads/context assembly, and 5m for asynchronous worker continuations from the durable claim (`ClassAsync`), with 5s bounded clock skew; issued-in-the-future, age over the class bound, past `expires_at`, and `epoch < MinEpoch` all fail closed. Expiry is always authoritative, including for the async class. No runtime asynchronous producer or consumer exists in this repository yet; the 5m class is package/contract support only.
- Org and (when supplied) agent and subject bindings must match the verified request scope. Subject binding (`VerifyParams.ExpectedSubjectID`) is checked when supplied; empty skips it at the package seam, and callers that require binding must supply a non-empty value. Subject mismatch fails closed with `ErrSubjectMismatch` (`subject_mismatch` metric label).
- The proxy requires subject binding: it derives the expected subject the same way the auth issuer does (validated `UserID`, else `TokenID`), fails closed with `500 SERVICE_DEGRADED` when both are empty, maps subject mismatch to the existing `403 SNAPSHOT_SIGNATURE_INVALID`, and requires `claims.permissions ==` the validated token permissions, failing closed with `403 SNAPSHOT_SIGNATURE_INVALID` and the `permission_mismatch` metric label on drift (never stamping mismatched permissions into the principal context).

Status is **implemented in this repository** when source and tests are present; this README does not claim hosted production readiness or live key-revocation propagation (the proxy reads `IBEX_PROXY_POLICY_REVOKED_KEY_IDS` at process startup, so changing it requires recreating the process/container with the new environment; no live propagation). Changes that alter the envelope or claims contract require an ADR update, consumer updates, and negative/cross-tenant tests.

## Verification

From the repository root:

```bash
go test ./packages/policysnapshot/...
go test ./services/auth/internal/grpc/ -run PolicySnapshot
go test ./services/proxy/internal/http/ -run PolicySnapshot
```

Consumers: `services/auth` (issuance), `services/proxy` (issuance fetch + verification middleware on protected routes).
