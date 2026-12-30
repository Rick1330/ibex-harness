# ibex-idempotency (Python)

Shared, canonical PostgreSQL request-idempotency ledger adapter for IBEX Python
services. It is the Python counterpart of the Go `packages/idempotency` ledger
and targets the same table (`ibex_core.idempotency_ledger`) and concurrency
semantics, so a claim taken by one runtime is observed identically by the other.

Contract: `request-idempotency-core.v1`.

## Layout

```text
packages/ibex_idempotency/
  pyproject.toml
  README.md
  src/
    ibex_idempotency/
      __init__.py         # public surface
      jcs.py              # compatibility shim re-exporting ibex_jcs (lives in packages/ibex_jcs)
      fingerprint.py      # canonical request hashing
      ledger.py           # PostgresIdempotencyLedger (inspect/claim/finalize/release)
      sessions.py         # tenant-scoped SQLAlchemy session helpers
  tests/
    test_jcs.py
    test_fingerprint.py
    test_ledger_unit.py
    test_sessions_rls_integration.py   # real-DB proof of the ibex_app pin
```

## Consumers

`services/worker` (extraction enqueue), `services/memory` (`POST /v1/memories`),
and `services/api` (agent-scoped management mutations, including atomic
`finalize_in_transaction`) consume `ibex-idempotency`. Each pins the package
via a path dependency and builds a trusted wheel in CI and Docker images
(`infra/scripts/build-ibex-idempotency-wheel.sh`).

The RFC 8785 encoder now lives in the zero-dependency `packages/ibex_jcs`
package. `services/mcp-operator` uses `ibex_jcs` directly through its
`policy_jcs.py` adapter (it no longer depends on `ibex-idempotency`);
`services/context` consumes `ibex_jcs` for encoding while keeping its strict
parser/normalizer in `policy_jcs.py`. `ibex_idempotency.jcs` remains a
compatibility shim that re-exports `ibex_jcs`.

```toml
[tool.uv.sources]
ibex-idempotency = { path = "../../packages/ibex_idempotency" }
```

## Request fingerprint (`request-idempotency-core.v1`)

`fingerprint_request` hashes one canonical envelope with SHA-256:

```text
{"contract":"request-idempotency-core.v1","method":"POST","path":"/v1/memories","payload":{...}}
```

- The canonical form is RFC 8785 JCS (`jcs/v1`): object keys sorted by UTF-16
  code units, ES6 string escaping, ES6 number formatting (implemented in
  `packages/ibex_jcs/src/ibex_jcs/jcs.py`; `ibex_idempotency.jcs` re-exports it).
- `path` is the registered route template, never a caller-built string, so the
  operation scope is server-assigned.
- The payload must be I-JSON. Integers outside `±(2^53-1)`, non-finite numbers,
  lone surrogates, and non-string object keys raise `CanonicalizationError`;
  callers fail closed instead of falling back to a different serialization.
- Duplicate object names are rejected where raw JSON is parsed (the Go
  canonicalizer); Python callers hand in an already-parsed mapping.
- Golden vectors shared with the Go implementation
  (`packages/idempotency/fingerprint.go`) live in
  `engineering/architecture-v2/contracts/request-idempotency-core-v1-vectors.json`
  and are read by the conformance suite and the Go package test.

## Semantics

- **Scope:** every claim is scoped to `(organization_id, agent_id, dedupe_key)`.
- **States:** the schema admits `claimed`, `finalized`, `reconciling`, and
  `failed_terminal`, and both adapters handle all four. A `reconciling` row
  returns an in-progress outcome whose Retry-After is derived from
  `reconcile_next_attempt_at` (at least 1 second, or 1 when unset/past); a
  `failed_terminal` row returns a terminal-failure outcome. Neither is
  reclaimed or replayed. Unknown states fail closed as an unsupported state.
- **Lease:** a `claimed` row carries `lease_expires_at` (default 120s). An expired
  claim may be reclaimed by any caller; the previous owner's token version then
  fails to finalize or release. The management API heartbeats the claim lease
  while the handler runs via `PostgresIdempotencyLedger.heartbeat` (version-fenced,
  interval lease/3, no version bump); the heartbeat shares the request event loop,
  so a synchronous block still stalls refresh, and there is no reaper/worker.
- **Replay:** a `finalized` row returns the stored `status_code` and
  `response_payload`; a matching key with a different `request_hash` is a
  conflict.
- **Inspection:** `inspect_org` is read-only: it reports per-org counts
  (`claimed`, expired `claimed`, `finalized`, `reconciling`, `failed_terminal`,
  and `unsupported` for only unrecognized states) plus whether the org has an
  active legal hold, through the same org-pinned session and an explicit
  organization predicate. It never deletes or reconciles an expired claim.
- **Retention:** the worker retention sweep deletes only `finalized` rows past
  the ledger window, except rows whose organization has an active legal hold
  (migration 000076, hold-aware since 000084). Migration 000085 adds a partial
  index on the finalized rows the sweep selects; 000086 refuses to continue if
  that index is INVALID. A live claim is never eligible, held or not.
- **Fail closed:** the adapter raises `LedgerError` when the ledger cannot admit
  or persist a mutation. Callers surface that as `503`, never as a silent
  no-op.

Rows are written in a transaction that pins the tenant role and sets the org
GUC, both transaction-local and in that order — `SET LOCAL ROLE ibex_app`, then
`set_config('app.current_org_id', …, true)` — mirroring `packages/pgtenant`
(`PinOrg`) in the Go runtime. The pin is what makes the policy apply: under the
owner login RLS is inert, and under a `NOINHERIT` capability login
(`ibex_runtime`, `ibex_worker`) the GUC alone leaves the statement executing as
a login that holds no table grant, which fails `42501`.

`app.is_service_account` is not written by either helper. Migration 000063
replaced that forgeable bypass with `current_user = 'ibex_service'` in
`ibex_core.rls_org_visible`, so no policy reads the GUC. The probe scope used by
`ping()` is deliberately left unpinned: it reads the catalog
(`to_regclass`, `has_table_privilege`) for the connected identity and no tenant
row.
