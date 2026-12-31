---
title: "ADR-0103: Per-org service credentials and scoped memory lookup"
description: "Architecture decision record 0103: replace install-wide API-to-AuthService service tokens with per-org, purpose-bound credentials, and make context resolve per-org/per-agent memory credentials by exact key."
adrId: "0103"
status: "Accepted"
date: "2026-12-23"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-23" id="0103"}
::

# ADR-0103: Per-org service credentials and scoped memory lookup

- **Status:** Accepted
- **Date:** 2026-12-23
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Related:** `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` (RQ3: S04/S05 residuals, issue #1148 intake), `engineering/architecture-v2/37-v1-tenancy-release-plan-2026-11-15.md` §3.4–§3.7, `engineering/architecture-v2/36-tenancy-posture-decisions-2026-11-14.md` D-S4
- **Depends on:** [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md), [ADR-0096](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0096-context-grpc-caller-authentication.md), [ADR-0097](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0097-v1-supported-profile.md), [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md)

## Context

Two tenancy findings remained partially closed after the stage-1 split:

- **S04 residual.** The API-to-AuthService static secret was split into a lifecycle value
  (`ValidateOperatorSession`, `RevokeOperatorSession`, `ConsumeStepUp`) and an issue value
  (`IssueOperatorSession`), and the three org-scoped methods require an `x-ibex-expected-org`
  assertion. Both values are still **per-install**: the same value is accepted for every
  organization, and a compromised API process holds both and can assert any org.
- **S05 residual.** Context sends one static memory bearer plus `X-Ibex-Org-Id`; memory derives
  the tenant from the token and refuses a header mismatch with 403 `ORG_MISMATCH`. The remaining
  gap is availability, not leakage: one token belongs to one org/agent, so serving another org
  or agent requires a per-scope credential lookup.

Issue #1148 records the same lookup gap for multiple agents: the bootstrap memory token is bound
to the bootstrap agent, so context retrieval for a second agent is refused
`AGENT_NOT_AUTHORIZED`. Memory already enforces `token.agent_id == request.agent_id` and
`token.org_id == header` on hot and search reads; the missing piece is a way for context to select
the right per-agent credential.

The stage-2 plan (`37` §3.7) names two candidate architectures: per-org credentials or mTLS
caller identity, and carries the per-org credential lookup and rotation lifecycle (`P1-17`).

## Decision

### 1. Per-org AuthService credentials (S04)

Create `ibex_core.service_credentials` with one row per `(org_id, purpose)` where purpose is
`auth_lifecycle` or `auth_issue`. The stored value is a SHA-256 digest of a high-entropy machine
secret; a unique constraint on the digest prevents the same secret from belonging to two
organizations or two purposes. The table is RLS-guarded with `rls_org_visible(org_id)`;
`ibex_service` holds the definer table privileges and `ibex_purge` holds only
`SELECT (org_id), DELETE` for the org-deletion saga (which removes the tenant's credential rows
before soft-cancelling the organization). Capability logins reach the table only through two
definers:

- `auth_find_service_credential_by_hash(bytea)` — active, non-revoked rows whose organization is
  active and not soft-deleted, granted to `ibex_auth` (the AuthService login);
- `bootstrap_upsert_service_credential(uuid, text, bytea)` — bootstrap-only writer with a
  purpose allowlist and named outcomes (`inserted`, `unchanged`, `rotated`, `hash_conflict`,
  `revoked_refused`, `org_missing`). Its caller, the installation-level `ibex_bootstrap` login,
  is a trusted provisioning identity that may reconcile any existing organization's rows; it is
  protected accordingly and still cannot bind one digest to two authorities or resurrect a
  revoked digest.

The AuthService interceptor no longer reads `IBEX_AUTH_LIFECYCLE_TOKEN` or
`IBEX_AUTH_ISSUE_TOKEN`. It validates `x-ibex-service-token` through the new digest reader,
requires the credential's purpose to match the RPC, requires `x-ibex-expected-org` on **all four**
service-path methods (including `IssueOperatorSession`), and refuses a credential whose org
differs from the asserted org. `IssueOperatorSession` also verifies the refresh token's org
against the asserted org before calling `RefreshPair`, so a wrong-org call neither rotates nor
burns the token family.

The API selects a per-org credential from `IBEX_API_AUTH_CREDENTIALS` (a strict JSON list) when
the org is present in it; an org absent from the map uses the existing single env pair as the
legacy compatibility fallback, which is bound to one org by its database row. When no legacy
value is configured, the call fails closed with the same generic invalid-session
`AuthFailedError` an invalid credential produces, so the response does not act as an
org-configuration oracle. Bootstrap reconciles the two rows for the bootstrapped organization
from the same env values (SHA-256 only; never logged or printed).

### 2. Scoped memory credential lookup (S05 + #1148 retrieval path)

Context accepts an optional strict JSON list in `IBEX_CONTEXT_MEMORY_CREDENTIALS` of
`{org_id, agent_id, token}` entries. `MemoryHttpClient` selects the exact `(org_id, agent_id)`
entry for each request; a mapped pair never falls back to the legacy token, and an unmapped pair
uses `IBEX_CONTEXT_MEMORY_API_TOKEN` only for single-org compatibility. A miss with no legacy
token raises `MemoryCredentialUnavailable` before any HTTP request and the retrieval branch
reports `memory_credential_unavailable`. Tokens must be PAT-shaped; duplicate keys, duplicate
token values, malformed JSON, and token reuse with the context gRPC caller token are refused at
startup with errors that never echo the value.

Memory's existing enforcement remains the authority: the tenant is derived from the validated
bearer, `X-Ibex-Org-Id` can only narrow it, and agent-scoped tokens reject a different agent. The
management API continues to issue agent-bound tokens (`POST /v1/tokens` with `agent_id` and
memory read/write permissions), but refuses a new agent-bound token for an agent that is not
active (AuthService subject binding enforces the same rule). Archiving or soft-deleting an agent
revokes every token bound to that `(org_id, agent_id)` in the same transaction, across token
types, so the next memory call fails closed; reactivation does not resurrect revoked tokens.
Because the bootstrap PAT and the bootstrap-managed memory service token are bound to the default
agent, archiving or deleting that agent also revokes them; an operator must issue a replacement
token through the API/rotation path, and a replacement does not clear the revoked managed
`memory-service` row: resolve it through the managed-row recovery in
`engineering/runbooks/RUNBOOK-credential-rotation.md` before rerunning bootstrap (bootstrap
refuses to resurrect a revoked managed row).
Agent-bound token creation locks the active agent row (`FOR SHARE`) inside the insert transaction,
so it serializes against the archive/delete transaction (which updates the agent row before
revoking tokens) and cannot commit a new live token for an archived/deleted agent.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| mTLS workload identity only | mTLS proves which process called, not which tenant it acts for. It must still be paired with an org-bound credential or verified tenant proof; adding a client-certificate issuance/rotation fleet for a single-node profile would add operational surface without addressing the org binding. Per-org tokens keep the org binding in the credential the server verifies. |
| Keep install-wide static tokens and rely only on `x-ibex-expected-org` | The asserted org is supplied by the same caller as the credential, so one leaked value still works for every org. The stage-1 assertion is a correctness fence against org-blind calls, not an authority boundary. |
| Argon2id for service-credential digests | AuthService credentials are 256-bit random machine values, not user-chosen passwords; they are not dictionary-attackable. Per-call Argon2 on the operator-session interrupt path would add latency for no security gain. SHA-256 over a value with a 32-byte minimum is the approved hash for high-entropy secrets; user PATs remain Argon2id in `ibex_core.tokens`. A short operator value is refused at startup/bootstrap. |
| A single shared credential map given to context and auth | Context needs memory tokens and the API needs auth tokens; they are different authorities held by different processes. Separate env maps keep each process to its own scopes. |
| Store memory tokens in the new table too | Memory already validates PAT-shaped tokens through AuthService `ValidateToken` and enforces org/agent binding; reusing that path preserves agent binding and cross-tenant tests without changing the memory wire contract. |

## Security reasoning and limits

- Each service credential is bound to one org and one purpose; a credential for org A is refused
  for org B and a lifecycle credential is refused on issue (and vice versa).
- Rotation replaces the digest on the `(org_id, purpose)` row; the previous value stops validating
  immediately. A revoked row is invisible to the lookup; reusing the same revoked value is
  refused, while a fresh value can replace it.
- No secret is logged, printed, or included in an error. `SecretStr`/`repr=False` cover the API
  and context configs and the Go/HTTP wire errors name only the purpose or field.
- **Honest scope.** A single-node API or context process holds the credentials of every org/agent
  it serves, so a compromised process can select another served credential. Per-org credentials
  limit a single leaked credential to one org and turn a wrong-org call into a refusal; they do
  not replace workload identity/compartmentalisation for a compromised multi-tenant process.
- The bootstrap PAT and managed memory service token are bound to the default agent (`agent_id`
  set), so archiving or deleting that agent revokes both; this is intended and the operator must
  replace them (bootstrap will not resurrect the revoked managed row). Tokens with `agent_id IS
  NULL` remain org-level PATs and can still read any agent in their org; that is the pre-existing
  agent-authorization model, not widened here. Archived agents cannot be issued new agent-bound
  tokens through the API or AuthService subject binding.
- AuthService credential validation adds one indexed digest lookup per operator-session call;
  ValidateToken's Argon2 path is unchanged.
- Rotation is an atomic replace (single active value per org/purpose), not a zero-overlap keyset;
  deployments coordinate the restart as with other service tokens.

## Consequences

- **Ops:** `IBEX_AUTH_LIFECYCLE_TOKEN` and `IBEX_AUTH_ISSUE_TOKEN` move from the Auth container to
  the bootstrap container; the Auth container no longer receives them. Auth startup no longer
  fails on missing static tokens, so the rollout order is migration → bootstrap seed → API/Auth
  recreate. Auth does not depend on `bootstrap` completing (`depends_on` no longer gates it);
  bootstrap must still seed the rows before operator-session calls are served. A deployment
  that skips the seed has no valid service credentials and fails closed on operator session
  calls.
- **Provisioning:** rerunning `ibex-bootstrap` for an existing org slug (with the new env values)
  rotates/replaces that org's two credential rows without touching its PAT; the bootstrap writer
  refuses the same digest for another org or purpose. Additional orgs are provisioned by running
  the same sanctioned command with their slug and credential values, and the API selects them via
  `IBEX_API_AUTH_CREDENTIALS`.
- **Context:** multi-org/multi-agent retrieval works when the operator supplies the exact map; an
  older single-org profile keeps working with the legacy token. Missing credentials are visible
  as `memory_credential_unavailable` rather than a generic error or a silent empty result.
- **Residual gaps (not closed by this ADR):** worker extraction writes can select exact
  per-org/per-agent tokens from `IBEX_WORKER_MEMORY_CREDENTIALS` (a mapped pair never falls
  back), but bootstrap-managed per-agent `service_token` rows and automatic multi-org credential
  reconciliation are not included; a compromised multi-tenant process can still choose among the credentials it holds;
  agent archive/delete publishes one token-revocation event per revoked id after commit, but a
  failed publish is only logged, so a cached validation can still live for the remaining
  validation-cache TTL (30 s default; fresh lookups fail closed and the window is bounded and
  self-recovering); hosted/HA and status-ledger promotions remain out of scope.
- **Evidence:** migration `000082_service_credentials`, definer/RLS grant matrix tests, auth
  validator/interceptor tests, API credential parser/lookup tests, context parser/client/retrieval
  tests, and agent archive/delete revocation tests. `S04`, `S05`, and #1148 stay partial/open
  until the merged change is verified and the remaining gaps above are dispositioned.

## Verification and residual disposition (2026-12-28)

This dated note does not change the decisions above. PRs #1562 (per-org AuthService credentials
and scoped memory lookup) and #1574 (worker per-agent memory credential lookup, shared parser)
merged the implementation described here. On the proof branch, two test additions exercise the
merged behavior:

- `services/auth/service_credentials_integration_test.go` constructs the in-process AuthService
  gRPC server (using the real service-credential repository/validator and
  `AuthzUnaryInterceptorWithServiceCredentials`) and connects as the `ibex_auth` capability login
  against live Postgres, with credentials seeded through the bootstrap definer as `ibex_bootstrap`.
  It proves purpose/org binding refusals, the required `x-ibex-expected-org` assertion, unknown and
  short credentials refused even when a matching short-digest row exists, rotation invalidating the
  previous value, and refused credentials for suspended or soft-deleted organizations. It also
  proves a valid PAT still authorizes a management RPC under the service-credential interceptor,
  while a service token alone on that RPC is refused (`Unauthenticated`).
- `services/context/tests/test_memory_credentials_http.py` runs `MemoryHttpClient` against a
  loopback HTTP server enforcing `token -> (org_id, agent_id)`. It proves exact token and org
  header selection for hot and search calls, a pair miss with no legacy token failing before any
  HTTP request, legacy-token fallback only for an unmapped pair, a cross-org mismatch surfacing as
  `MemoryHttpForbidden`/403 rather than an empty result, and rotation refusing the retired token as
  a refused bearer (401, typed `MemoryHttpError`, not `MemoryHttpForbidden`) while accepting the
  replacement.

Remaining open, and the reason `S04`, `S05`, and #1148 are not promoted: bootstrap-managed
per-agent `service_token` rows and DB-distributed credentials for #1148 are not implemented; an
unmapped pair still falls back to the single legacy token when one is configured; a single API
process holds and can select any org credential it serves; rotation is an atomic replace with no
zero-overlap window and no automatic rotation; and token revocation publish remains best-effort
with the bounded validation-cache window. Removing a pair from the env map while a legacy token is
configured makes the pair unmapped and it silently falls back to the legacy token (operator must
remove the legacy token to disable fallback).

Superseded for the bootstrap-managed per-agent row half by the 2026-12-28 implementation note below; DB-distributed credential lookup, legacy fallback, rotation model and revocation window remain open.

## Implementation note (2026-12-28): bootstrap-managed per-agent service tokens

This branch implements the bootstrap-side issuance path for #1148. Migration
`000088_bootstrap_agent_service_token` must merge after #1576's `000087`; do not
merge this branch before `000087` is on main, and renumber the pair (plus its
`bootstrapDefiners` entry) if another migration lands ahead of publish. It adds
`bootstrap_upsert_agent_service_token` (owned by `ibex_service`, SECURITY
DEFINER, EXECUTE for `ibex_bootstrap` only), and the bootstrap command parses
the strict `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` map with the same contract as
the Python parser, precomputes prefixes and Argon2id hashes before the
transaction, and reconciles one active `service_token` row named
`memory-agent-service` per `(org_id, agent_id)` with `user_id` NULL and
permissions 3. `infra/scripts/gen-v1-memory-credential.sh` mints operator
entries and the v1 flow reuses the same token values in the context and worker
maps. A map entry does not revoke on removal: revocation is explicit (API or
agent archive/delete), and a revoked row is refused until deleted.

Remaining residual (unchanged by this note): credentials are still distributed
through static environment maps rather than a DB-distributed credential lookup,
an unmapped pair still falls back to the legacy single token when one is
configured, rotation remains an atomic replace with no zero-overlap window or
automatic rotation, and revocation publish remains best-effort with the bounded
validation-cache window. `S04`, `S05`, and #1148 stay unpromoted until the
merged change is verified and these residuals are dispositioned.

## Merged-evidence status (2026-12-29)

This note records merged evidence only; it does not change the decisions or close the remaining
residuals.

- Bootstrap-managed per-agent `memory-agent-service` rows landed in #1594 (`cdb387b87`, migration
  `000088_bootstrap_agent_service_token`) and are on `origin/main`.
- The proof tests named in the 2026-12-28 note are merged on `origin/main`:
  `services/auth/service_credentials_integration_test.go` and
  `services/context/tests/test_memory_credentials_http.py` (`a72ace75d`, `19d9706ea`,
  `141150935`, `1baa4279b`). Their assertions that an unmapped pair falls back to the legacy token
  describe the current implementation until the legacy-fallback residual is closed.
- S08 guard closures #1610 (`a695bb05`), #1621 (`d4c165025`), #1638 (`2f9e3fcaa`), and #1642
  (`4f92d199d`..`76f6bc8eb`) are merged; remaining guard limits are listed in
  `infra/scripts/check-tenant-pin.py` and S08 stays open pending owner accepted-limit sign-off.

Remaining open residuals: DB-distributed credential lookup (the retrieval lookup is still an env
map; `tokens` and `service_credentials` store only hashes), legacy single-token fallback for
unmapped pairs, single-process selection of any served credential, atomic-replace rotation with no
zero-overlap window or automatic rotation, and best-effort revocation publish with the bounded
validation-cache window. S04, S05, and #1148 stay partial until these are dispositioned.

## Served-scope implementation note (2026-12-31)

Merged #1666 (feature `ee44648aa`, merge `956d387a3`) implements per-process served credential
scopes. The API declares `IBEX_API_SERVED_ORGS` (`services/api/app/auth/served_orgs.py`), and the
context and worker declare exact `(org_id, agent_id)` scopes through `IBEX_CONTEXT_SERVED_SCOPES`
and `IBEX_WORKER_SERVED_SCOPES` using the shared `ibex_credentials.scope` parser. Out-of-scope
requests fail with the same generic invalid-token or `MemoryCredentialUnavailable` outcome as a
missing or invalid credential. This narrows the earlier "single-process selection of any served
credential" residual: a process is limited to its declared served scope, and operators can assign
disjoint scopes to separate processes as an operational compartmentalisation model. It does not
change the honest scope above: a process still holds the credentials configured for it, so this is
not workload isolation. DB-distributed credential lookup, legacy fallback for unmapped pairs,
zero-overlap/automatic rotation, and the best-effort revocation window remain open; S04, S05,
and #1148 stay partial.

## DB-distributed credential lookup addendum (2026-12-31)

This dated addendum records the RQ3-C slice from [ADR-0108](0108-db-distributed-agent-memory-credential-lookup.md)
without rewriting the decisions or notes above. Migration `000103_agent_memory_credential_lookup`
adds `ibex_core.agent_memory_credentials` (sealed per-`(org, agent)` PATs under the dedicated
`IBEX_MEMORY_CREDENTIAL_KEY`), the `ibex_context` capability login with EXECUTE only on
`ibex_core.lookup_agent_memory_credential`, and the bootstrap definers that reconcile, seal, and
sweep managed `memory-agent-service` rows. Context and worker can set
`IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db` / `IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE=db` (the v1
profile's default) and resolve the exact `(org, agent)` credential from the database with no env
map and no legacy fallback. Bootstrap seals map entries and auto-mints/seals the default agent
when the key is configured; archive/delete revokes immediately and the next bootstrap run sweeps
inactive agents. Served scopes in `db` mode are app-level selection policy, not a confidentiality
boundary, and the sealed plaintext remains recoverable by any holder of the key.

Remaining residuals (still open, so S04/S05/#1148 stay partial): the legacy env-mode source and
single-token fallback remain in code for compatibility; no key ring or zero-overlap/automatic
rotation; a compromised context/worker/bootstrap process can decrypt every active credential;
the best-effort revocation publish window is unchanged; hosted/HA and status-ledger promotion
remain out of scope. See the addendum in ADR-0108 and `engineering/runbooks/RUNBOOK-credential-rotation.md`.
