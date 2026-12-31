---
title: "ADR-0108: DB-distributed per-agent memory credential lookup"
description: "Architecture decision record 0108: seal per-(org, agent) memory service credentials in ibex_core.agent_memory_credentials and serve them to context and worker through a least-privilege SECURITY DEFINER lookup instead of static environment maps."
adrId: "0108"
status: "Proposed"
date: "2026-12-31"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Proposed" date="2026-12-31" id="0108"}
::

# ADR-0108: DB-distributed per-agent memory credential lookup

- **Status:** Proposed (recorded decision; pending lead merge and verification)
- **Date:** 2026-12-31
- **Author:** Elshaday Mengesha (@Rick1330)
- **Related:** issue #1148, PACK RQ3-C, [ADR-0103](0103-per-org-service-credentials.md) (superseded for the DB-distributed slice only by addendum; body unchanged), [ADR-0084](0084-g0-principal-agent-binding-and-idempotency.md), [ADR-0096](0096-context-grpc-caller-authentication.md), [ADR-0097](0097-v1-supported-profile.md), [ADR-0098](0098-remove-forgeable-service-bypass.md)
- **Depends on:** migrations `000103_agent_memory_credential_lookup` (table, role, definers) and `000104_agent_memory_credential_lookup_index` (concurrent `tokens` partial index), `ibex_context` capability login.

## Context

ADR-0103 and its 2026-12-28 implementation note moved per-agent memory credentials from a
single install-wide token to exact `(org_id, agent_id)` tokens, first in process environment
maps (`IBEX_CONTEXT_MEMORY_CREDENTIALS`, `IBEX_WORKER_MEMORY_CREDENTIALS`) and then as
bootstrap-managed `memory-agent-service` rows in `ibex_core.tokens`. Two residuals remained:

- The plaintext token was still distributed through static environment maps to every context
  and worker process. Adding an agent required editing `.env` for three services and
  recreating them; a process held every served token in its environment and in process memory,
  and a token rotation was a coordinated map rewrite plus container recreation.
- `ibex_core.tokens` stores only an Argon2id digest and prefix, so no process could resolve
  a per-`(org, agent)` bearer from the database at request time. Context and worker needed
  the plaintext, not the digest.

The v1-single-node profile runs one context process and one worker process, but issue #1148
asks for a DB-distributed lookup so `(org, agent)` selection comes from authoritative rows
rather than a parallel environment copy, and so bootstrap can seal and reconcile per-agent
credentials in one place.

## Decision

### 1. Sealed credential table and definers (migration 000103)

`ibex_core.agent_memory_credentials` stores one row per managed `memory-agent-service`
token: `token_id` (PK, FK `ibex_core.tokens`), `org_id`, `agent_id`, `key_id`,
`wrapped_dek` (60 bytes), `ciphertext` (29..512 bytes), timestamps. The unique
`(org_id, agent_id)` constraint and agent/org FK mirror the token binding. The table is
RLS-guarded with `rls_org_visible(org_id)`; `ibex_service` owns table privileges; `ibex_purge`
may only `SELECT (org_id)` and `DELETE` for org deletion. No plaintext token or raw key is
stored.

Four `SECURITY DEFINER` functions owned by `ibex_service`:

- `bootstrap_upsert_agent_memory_token(org, agent, hash, prefix, permissions)` (EXECUTE
  `ibex_bootstrap`) — reconciles the active managed token row; on an archived or soft-deleted
  agent it revokes the active managed row and deletes its sealed rows (`agent_inactive`), while
  a paused or suspended agent returns `agent_inactive` and keeps its managed token and sealed
  row so reactivation resolves the same credential; a revoked managed row is never reactivated
  (`revoked_refused`).
- `bootstrap_upsert_agent_memory_credential(token_id, org, agent, key_id, wrapped_dek,
  ciphertext)` (EXECUTE `ibex_bootstrap`) — writes the sealed row for the exact active managed
  token and active agent; deletes any stale sealed row for the same `(org, agent)`.
- `bootstrap_reconcile_agent_memory_credentials(org)` (EXECUTE `ibex_bootstrap`) — org-scoped
  set-based sweep: revokes active managed tokens whose agent is missing, foreign, soft-deleted,
  or archived, and deletes sealed rows not backed by an active managed token for an active,
  paused, or suspended agent in an active org (paused/suspended agents keep their rows, and
  `lookup_agent_memory_credential` still returns zero rows for them). Runs on every bootstrap
  run.
- `lookup_agent_memory_credential(org, agent)` (EXECUTE `ibex_context`, `ibex_worker`) —
  returns `token_id, token_prefix, key_id, wrapped_dek, ciphertext` for exactly one active
  managed credential; NULL input returns zero rows; more than one matching row raises
  `cardinality_violation` with a constant message. Every predicate the token model requires
  (active org, active non-deleted agent, exact token type/name/permissions=3, `user_id IS NULL`,
  not revoked, not expired) is enforced inside the function.

### 2. `ibex_context` capability login

The migration creates `ibex_context` inert (no password, `CONNECTION LIMIT 0`, `NOINHERIT`,
`NOBYPASSRLS`, no memberships) and revokes memberships in both directions with every other
capability role. It receives `USAGE ON SCHEMA ibex_core` and `EXECUTE` on
`lookup_agent_memory_credential` only — no table grants. `migrate provision` makes it a normal
capability login alongside the existing four, with a generated password
(`IBEX_CONTEXT_DB_PASSWORD`).

### 3. Sealing key and envelope

A dedicated AES-256-GCM key, `IBEX_MEMORY_CREDENTIAL_KEY` (base64 32 bytes), with key id
`IBEX_MEMORY_CREDENTIAL_KEY_ID` (default `v1`), seals per-agent credentials. It is **separate**
from `IBEX_CREDENTIALS_MASTER_KEY` (which remains Auth-only for provider keys). Only
bootstrap, context, and worker receive it. The envelope wraps a random 32-byte DEK under the
KEK and seals the PAT under the DEK, in both layers authenticating a canonical AAD bound to
`(key_id, token_id, org_id, agent_id, token_prefix)`. `key_id` is stored on the row and must
match the process key id; there is no key ring.

`make v1-secrets` generates the key (`openssl rand -base64 32`) and `--force` **preserves** it
like the provider master key and repository passphrase: losing it makes every sealed row
undecryptable. Rotation is a destructive re-seal through bootstrap under a new key (see
`engineering/runbooks/RUNBOOK-credential-rotation.md`); `--force` never rotates it silently.

### 4. Bootstrap sealing and auto-mint

Bootstrap reads `IBEX_MEMORY_CREDENTIAL_KEY` (and `_ID`) and the optional
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` map. For each map entry it reconciles the managed token
row, then seals the token into `bootstrap_upsert_agent_memory_credential`. When a key is
configured and the default agent has no map entry, bootstrap auto-mints a fresh PAT-shaped
token for the default agent, reconciles and seals it for that run — the plaintext exists only
in memory and is never printed. Each run then runs the org-scoped reconcile sweep; inactive
map entries are non-fatal `agent_inactive` (archived/soft-deleted agents have their managed
rows revoked/deleted; paused/suspended agents keep their managed token and sealed row).
The legacy `memory-service` token row (`IBEX_MEMORY_API_TOKEN`) is unchanged.

### 5. Context DB credential source

`IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE` accepts `env` (code default; legacy env map/token)
or `db` (the v1 profile sets `db`). In `db` mode:

- `IBEX_CONTEXT_MEMORY_CREDENTIALS` and `IBEX_CONTEXT_MEMORY_API_TOKEN` must be empty/absent
  (startup refuses a non-empty value); there is no env or legacy fallback.
- `IBEX_CONTEXT_DATABASE_URL` (the `ibex_context` login) and a valid
  `IBEX_MEMORY_CREDENTIAL_KEY`/`_ID` are required; an invalid key id/key fails startup.
- At startup the pool connects and asserts the login is `ibex_context` (not owner, not
  superuser); a failure fails startup before serving. The pool closes on shutdown.
- For each hot/cold branch the client resolves once for the exact `(org_id, agent_id)`,
  bounded by the branch deadline and `IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS`
  (default 250 ms). No cross-request token cache is kept.
- Missing row, capability failure, ambiguous row, key-id mismatch, or decrypt failure collapse
  to the same generic `MemoryCredentialUnavailable`/`memory_credential_unavailable` with no
  secret or connection detail.
- A served scope (`IBEX_CONTEXT_SERVED_SCOPES`) is checked before lookup; unset means
  unrestricted over active DB rows.

### 6. Worker DB credential source

`IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE` accepts `env` (code default) or `db` (the v1 profile
sets `db`). The worker uses the existing `POSTGRES_DSN` / `IBEX_WORKER_DATABASE_URL`
(`ibex_worker` login) and the same key/key-id, with
`IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS` (default 250 ms). In `db` mode it refuses a
non-empty `IBEX_WORKER_MEMORY_CREDENTIALS` map or `IBEX_WORKER_MEMORY_API_TOKEN`, requires a
database URL and valid key, resolves once per extraction task before provider or engine work,
and has no env/legacy fallback or cross-task token cache. Lookup failures collapse to the same
generic `MemoryCredentialUnavailable`.

### 7. Composition

In `infra/compose/v1-single-node/compose.yml`, bootstrap, context and worker receive
`IBEX_MEMORY_CREDENTIAL_KEY`/`_ID`; context and worker set their source to `db` by default and
no longer receive `IBEX_CONTEXT_MEMORY_API_TOKEN`/`IBEX_CONTEXT_MEMORY_CREDENTIALS` or
`IBEX_WORKER_MEMORY_API_TOKEN`/`IBEX_WORKER_MEMORY_CREDENTIALS`. Bootstrap keeps the legacy
`IBEX_MEMORY_API_TOKEN` and `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`. The `context` service keeps
only the `ibex_context` DSN and optional served scopes.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Keep static env maps (ADR-0103 status quo) | Every holder needs the plaintext in its environment; adding or rotating an agent is an env edit plus coordinated container recreation, and the maps can drift from the authoritative token rows. DB lookup makes the sealed row and the active token the source of truth. |
| Fetch the Argon2id token row and compare hashes | The hash is one-way: a process needs the plaintext bearer to call memory. Storing plaintext in the DB would leak it on a database read; sealing it under a key held only by the three processes keeps the database at ciphertext. |
| Store the PAT in a KMS/secret manager | Adds a new external dependency and runtime credential path to the v1 single-node profile, which is a self-hosted Compose deployment with no KMS. A local KEK matches the existing provider-credential envelope design (ADR-0074). |
| One key per org or per agent | Key fan-out and rotation/backup complexity for a single-node profile with no per-tenant KMS isolation benefit: the same processes hold the key. A single dedicated key with key-id metadata is the honest boundary; see limits below. |
| Reuse `IBEX_CREDENTIALS_MASTER_KEY` | It is Auth-only by design; sharing it would expand that key's blast radius to context/worker and couple provider-key rotation to memory-credential rows. |
| Grant the lookup role table SELECT | A direct table grant lets `ibex_context` read every tenant's sealed row and would need its own RLS path. The SECURITY DEFINER function returns exactly one exact pair and keeps the role to one EXECUTE grant. |
| Support a key ring for overlap rotation | No zero-overlap runtime claim exists; the key id is stored so a row records which key sealed it, and rotation is a destructive re-seal via bootstrap. A key ring is deferred. |

## Security reasoning and limits

- **Honest confidentiality boundary.** The sealed plaintext is **recoverable** by anyone who
  holds `IBEX_MEMORY_CREDENTIAL_KEY`. A database compromise without the key yields ciphertext
  only; a process compromise of bootstrap, context, or worker — or a host compromise that can
  read their environment — yields both the key and database access and can decrypt every
  active agent credential. Sealing protects the database at rest, not a compromised runtime.
- **Served scopes are app-level policy.** In `db` mode an unset served scope is unrestricted
  over active DB rows; a configured scope limits which pairs a process will resolve. This is a
  normal-operation selection policy, **not** a confidentiality boundary: a process holding the
  key and a DB login could query outside its scope. Disjoint scopes across separate processes
  remain an operational compartmentalisation option only; the env mode remains available for
  narrower compartmentalisation where each process holds only its own tokens.
- **Token format and prefix uniqueness.** Sealed plaintext is a PAT-shaped value; the token
  prefix remains unique in `ibex_core.tokens` and the managed-token definers refuse a prefix
  already bound to another row (`prefix_conflict`).
- **No widened grants.** `ibex_context` has no table grants and only EXECUTE on the lookup
  function; `ibex_purge` is unchanged beyond `SELECT (org_id), DELETE` on the new table for
  the org-deletion saga. `ibex_worker` gains only EXECUTE on the lookup function.
- **Agent lifecycle.** Archiving or deleting an agent revokes its agent-bound tokens
  immediately in the existing lifecycle transaction; the next bootstrap reconcile sweep revokes
  any managed token and deletes its sealed row for a soft-deleted or archived agent. Pausing or
  suspending an agent leaves its managed token and sealed row in place, and lookups return zero
  rows until reactivation; bootstrap skips a paused/suspended map entry non-fatally
  (`agent_inactive`) without revoking or deleting it. Bootstrap also refuses to write a sealed
  row for an inactive agent (`agent_inactive`). Removing a map entry for an active agent from
  `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` does not revoke that row (the default agent is the
  exception: with no map entry it is auto-minted and the managed row is rebound).
- **Key loss and rotation.** Losing the key makes all sealed rows undecryptable and DB lookup
  fails closed (generic unavailable). Rotation requires a new key/key-id and re-sealing through
  bootstrap; the old key must be retained for backup restore that expects it, and a backup
  restore without the key fails closed. Key backup is an operator obligation, not an in-repo
  recovery step.
- **Legacy env-mode fallback remains open.** Code keeps `env` as the default source so existing
  deployments and tests do not break; explicit `env` mode still allows the single legacy token
  and the legacy fallback residual recorded in ADR-0103. Operators must set `db` (the v1 profile
  does) to use the published rows.

## Consequences

- **Migration and rollout.** Apply migrations `000103` and `000104` (the latter builds the `tokens` partial index concurrently), run `make v1-secrets` to generate
  `IBEX_CONTEXT_DB_PASSWORD` and `IBEX_MEMORY_CREDENTIAL_KEY`, run `make v1-provision` to make
  `ibex_context` a normal capability login, then rerun bootstrap to seal the default agent and
  map entries. Context and worker switch to `db` together. The migration is additive and
  forward-only. A pre-existing deployment that stored per-agent tokens only in env maps must
  rerun bootstrap with those values in `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` so the rows exist,
  or continue with `IBEX_*_MEMORY_CREDENTIAL_SOURCE=env`. Every `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`
  entry must be a fresh PAT-shaped value generated by `infra/scripts/gen-v1-memory-credential.sh`
  (or a value bootstrap already manages): do **not** copy a management-API-issued token into the
  map, because its prefix already belongs to a `tokens` row and bootstrap refuses it with
  `prefix_conflict`; revoke API-issued tokens separately through the management API.
- **Operations.** Adding an agent is add-to-bootstrap-map + rerun bootstrap; no context/worker
  env edit. Rotation is a re-seal through bootstrap with a fresh token; archive/delete is
  immediate revocation plus the next bootstrap sweep. See
  `engineering/runbooks/RUNBOOK-credential-rotation.md`.
- **Observability/failure.** Lookup failures are generic and non-oracular; the branch outcome
  remains `memory_credential_unavailable`. No key, DSN, ciphertext, or token is logged or
  echoed.
- **Residuals.** Legacy env-mode fallback and single legacy token remain in code; no key ring
  or zero-overlap rotation; no automatic rotation; a compromised context/worker/bootstrap
  process can decrypt every active credential; worker DB lookup maps transient store failures to
  the same non-retryable generic `MemoryCredentialUnavailable` (distinguishing transient lookup
  failures for Celery retry remains a follow-up); hosted/HA and status-ledger promotion are out
  of scope.

## Verification

Planned and present verification for the merge (not a promotion claim):

- Migration/integration tests for the definers, RLS, grant matrix, `ibex_context` login and
  lookup outcomes (`infra/migrations/postgres/tenancy_agent_memory_credentials_{lookup,bootstrap,validation,reconcile,grants,helpers}_test.go`).
- Crypto envelope/AAD tests in Go (`packages/crypto/agent_memory_credential_test.go`) and Python
  (`packages/ibex_credentials/tests/test_sealed.py`, `test_credential_store.py`).
- Bootstrap sealing, auto-mint, sweep and failure-path tests
  (`services/auth/internal/bootstrap/agent_memory_*_test.go`, integration harness).
- Context DB credential tests (`services/context/tests/test_memory_credentials_db_{config,runtime,http}.py` +
  `memory_credentials_db_support.py`) and worker DB credential tests
  (`services/worker/tests/unit/test_memory_credentials_db.py`).
- Compose capability DSN check (`infra/scripts/check-compose-capability-dsns.py`).

### Local verification (2026-12-31)

Run locally on the feature branch; the slice is not merged and this is not a status
promotion. Status remains Proposed.

- `go test ./packages/crypto/... ./services/auth/internal/bootstrap/... ./infra/migrations/postgres` — ok.
- Integration packages compile: `go test -tags=integration -run '^$'` on the affected Go packages — compile ok.
- Context suite — `721 passed, 6 subtests passed`.
- `packages/ibex_credentials/tests` — `81 passed`.
- Worker unit suite — `1064 passed, 6 skipped`.
- Targeted live PostgreSQL migration (`TestAgentMemoryCredential*`) and bootstrap `AgentMemory` integration tests passed against disposable `pgvector/pgvector:pg16` (full migration suite not run locally; CI covers).
- Scripts tests — compose capability DSN `9 OK`, backup credentials `30 PASS`, redact logs `23`, schema doc `42`, `check-tenant-pin`, `agent-docs-check.sh fast`, `site check:claims` passed.
- Targeted live PostgreSQL integration (migration definers, RLS, grant matrix, `ibex_context` login, lookup outcomes, bootstrap reconcile/rotation/archived-agent) passed locally against a disposable `pgvector/pgvector:pg16` container via `POSTGRES_TEST_DSN`; the full migration integration suite was not run locally and runs in CI.

## References

- Issue #1148; PACK RQ3-C.
- Migration `infra/migrations/postgres/000103_agent_memory_credential_lookup.up.sql` and `infra/migrations/postgres/000104_agent_memory_credential_lookup_index.up.sql`.
- [ADR-0103](0103-per-org-service-credentials.md) — per-org service credentials and scoped
  memory lookup (body unchanged; addendum records this slice).
- [ADR-0074](0074-provider-credential-storage.md) — provider credential envelope (separate
  Auth-only master key).
- [ADR-0098](0098-remove-forgeable-service-bypass.md) — capability logins and definer model.
- `infra/compose/v1-single-node/compose.yml`, `infra/scripts/gen-v1-secrets.sh`.
- `engineering/ENVIRONMENT_VARIABLES.md`, `engineering/DEPLOYMENT.md`,
  `engineering/DATABASE_SCHEMA.md`, `engineering/runbooks/RUNBOOK-credential-rotation.md`.
