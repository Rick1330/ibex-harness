# request-idempotency-core.v1 conformance suite

Cross-runtime evidence that every IBEX mutating runtime which admits requests
through `ibex_core.idempotency_ledger` obeys the same durable claim contract:

| Runtime | Surface | Ledger |
| --- | --- | --- |
| proxy (Go) | `POST /v1/sessions/{id}/terminate`, non-streaming `/v1/chat/completions` | `packages/idempotency.PostgresLedger` |
| worker (Python) | enqueue facade (`app/idempotency_ledger.py`) for `/internal/extraction/enqueue` | `ibex_idempotency.PostgresIdempotencyLedger` |
| memory (Python) | `POST /v1/memories` | `ibex_idempotency.PostgresIdempotencyLedger` |
| management API (Python) | agent-scoped mutations: `PATCH`/`DELETE /v1/agents/{agent_id}`, `POST .../{activate,pause,archive}` | `ibex_idempotency.PostgresIdempotencyLedger` |

## What this covers

* **Ledger semantics** (real PostgreSQL): owned → finalized → replay, conflict on
  a reused key with a different body, in-progress with a retry hint, lease
  reclaim that fences the stale owner, release/reopen, per-`(org, agent, key)`
  scope, and RLS isolation between orgs.
* **Crash/replay recovery**: a claim committed by a process that dies before
  `finalize` is recovered after lease expiry by a restarted ledger instance, and
  the stale owner is fenced off.
* **Fingerprint vectors**: the frozen `request-idempotency-core.v1` canonical
  bytes and SHA-256 for every entry in
  `engineering/architecture-v2/contracts/request-idempotency-core-v1-vectors.json`
  (key order, UTF-16 key ordering, control/Unicode escaping, number formatting,
  integer-domain limits, absent/null fields). The same file drives the Go test
  in `packages/idempotency/fingerprint_test.go`, so a canonicalization change
  that only one runtime makes fails.

The Go side of the conformance evidence lives in
`packages/idempotency/ledger_postgres_integration_test.go` (`-tags=integration`).

## Running locally

```bash
# compose-test Postgres on :5433, migrated to head:
POSTGRES_TEST_DSN=postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable \
  bash infra/scripts/idempotency-conformance-ci.sh
```

Run directly with `pytest` and no DSN, the suite skips (does not fail) so it can
be collected without a database. `infra/scripts/idempotency-conformance-ci.sh`
sets `IBEX_IDEMPOTENCY_CONFORMANCE_REQUIRED=1`, which turns a missing DSN or an
unreachable PostgreSQL into a failure so a silent skip can never remove the
evidence gate in CI.
