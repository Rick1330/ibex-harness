---
title: "ADR-0104: Idempotency claim-lease heartbeat and expiry/reconciliation policy"
description: "Architecture decision record 0104: make claim-lease heartbeat a shared ledger capability, configure the proxy ledger lease, introduce server-assigned operation scopes, define the reconciling/failed_terminal expiry policy, and scope the reconciliation worker and migration."
adrId: "0104"
status: "Accepted"
date: "2026-12-29"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-29" id="0104"}
::

# ADR-0104: Idempotency claim-lease heartbeat and expiry/reconciliation policy

- **Status:** Accepted
- **Date:** 2026-12-29
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Related:** `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` (GAP-001, C8e), `engineering/architecture-v2/18-gap-register.md` (GAP-001), `engineering/architecture-v2/03-contract-registry.md` (`idempotency-operation.v1`), [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md), [ADR-0105](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0105-worker-enqueue-durable-outbox.md)
- **Depends on:** [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md) (G0 idempotency contract), [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md) (RLS and capability-role model)

## Context

GAP-001 remains open. The PostgreSQL idempotency ledger already implements claim/finalize/replay/conflict/lease
handling, legal-hold-aware retention, and shared JCS fingerprinting, but the claim-lease heartbeat shipped for the
bounded agent-scoped management-API slice is event-loop-bound and no worker or reaper exists to decide what happens
to an expired claim. Proxy chat/session termination, memory create, and worker enqueue claim paths do not heartbeat;
the proxy termination ledger hard-codes a 2-minute lease in `services/proxy/internal/bootstrap/wire.go:381`; and the
worker enqueue path keeps its admission/dispatch-then-finalize boundary.

Expired `claimed` rows are currently reclaimable on retry. That is acceptable for uncertain-effect operations, but not
for operations whose effect can be proven absent under an atomic transaction, and there is no policy for a claim that
must not be silently re-executed or for a terminal failure.

This ADR is a decision record, not implementation evidence. GAP-001 and GAP-006 remain open; no hosted/HA claim is
made. Acting owner across G0 roles is Elshaday Mengesha (@Rick1330); no independent reviewer is named (D1 open).

## Decision

**1. Heartbeat is a shared ledger capability.** Add a Go `Heartbeat(ctx, ClaimToken) (bool, error)` to
`packages/idempotency` and a shared Python helper in `packages/ibex_idempotency`, extracted from the existing
management-API helper in `services/api/app/idempotency.py`. Both run the same fenced SQL as the existing Python
`_HEARTBEAT_CLAIM_SQL` (`packages/ibex_idempotency/src/ibex_idempotency/ledger.py:80-88,473-492`): the update matches
`organization_id`, `agent_id`, `dedupe_key`, `request_hash`, `version`, and `state='claimed'`, extends
`lease_expires_at`, does not bump `version`, and returns false when the claim is no longer owned. The first beat runs
after `lease/3` (1-second floor), with a detached/cancellable context, and the loop is stopped and drained before any
terminal write. A `false` result stops the loop; transient errors continue the loop and are logged without secrets or
claim content. Apply it to proxy chat and session-termination claims, memory create, and worker enqueue; the
management API keeps its existing behavior.

**2. Proxy lease is configurable.** `IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE` sets the proxy idempotency ledger lease,
defaulting to 2 minutes (today's hard-coded value in `services/proxy/internal/bootstrap/wire.go:381`), validated at
`>= 3s` so `lease/3` is at least the 1s heartbeat floor and the first renewal runs before expiry; `>= 3s` satisfies
"strictly longer than the `max(1s, lease/3)` heartbeat interval with margin" (it rejects a 500ms lease). The heartbeat
interval is `max(1s, lease/3)`. Do not size the lease to the provider timeout: the default provider
timeout is also 2 minutes, and heartbeating is what prevents claim expiry during a long provider call.

**3. Server-assigned operation identity.** Add an optional nullable `operation_scope` column to
`ibex_core.idempotency_ledger`. The server assigns it from a fixed registry per registered operation:
`chat.completion`, `session.terminate`, `worker.extraction.enqueue`, `memory.create`, and
`management.agent.mutation`. No caller may choose the scope. Existing rows with NULL or unknown scope are never
auto-reconciled.

**4. Expiry state machine and policy.** An expired `claimed` row remains reclaim-on-retry for uncertain-effect
operations (`chat.completion`, `session.terminate`) in V1. Registered atomic-transaction operations (`memory.create`,
`management.agent.mutation`, and `worker.extraction.enqueue` only after the durable outbox slice in ADR-0105) may be
fenced with a `version` bump to `reconciling`, then proven no-effect and released (deleted) by a reconcile hook; a
legal hold defers destructive cleanup. `failed_terminal` is entered only on a proven terminal condition, a hook
terminal decision, or maximum attempts. `reconciling` is retried with bounded backoff; neither `reconciling` nor
`failed_terminal` is ever reclaimed as a fresh claim. Callers map `reconciling` to an in-progress 409 with
`Retry-After` derived from `reconcile_next_attempt_at`, and `failed_terminal` to the typed 409
`IDEMPOTENCY_TERMINAL_FAILURE` (`terminal_failed` outcome); neither state is replayed or claimed. Retain
`failed_terminal` for 30 days (legal-hold-aware) and `reconciling` until resolved; retention never deletes `claimed`
or `reconciling` rows, and existing finalized retention is unchanged.

**5. Migration.** A later migration (expected `000090`; renumber at implementation if that number is taken) adds the
nullable columns `operation_scope`, reconcile bookkeeping (`reconcile_attempts` default 0, `reconcile_reason`,
`reconcile_next_attempt_at`, `reconcile_lease_expires_at`, `reconcile_last_error`), a partial index for due
reconcile rows, and check constraints requiring `lease_expires_at IS NULL` for `reconciling`/`failed_terminal` and a
next-attempt timestamp for `reconciling`. A least-privilege capability role is granted only to `ibex_worker`.
`SECURITY DEFINER` functions are owned by `ibex_service` with bounded arguments and a fixed `search_path`. The
hold-aware terminal-retention function shares `retention_sweep_lock_shared()`. The down migration refuses to proceed
while any `reconciling` or `failed_terminal` row exists. Read-only inspection reports separate counts for each state.

**6. Reconciliation worker.** Add the maintenance task `ibex.worker.maintenance.reconcile_idempotency`, registered in the
worker task names, routes, and beat schedule, and requiring a contract-registry event row before it is enabled. It
processes bounded batches (for example 10), takes a lease, allows at most 5 attempts, and retries with exponential
backoff plus jitter capped at 1 hour. Reconcile hooks are registered in a registry keyed by `operation_scope`; there
is no generic reconcile-anything hook. Metrics and logs are sanitized and contain no idempotency keys, request hashes,
or claim content. The `worker.extraction.enqueue` hook is registered only after its outbox makes finalize atomic
(ADR-0105).

## Consequences

- GAP-001 remains open and this record is not evidence that the migration, worker, or heartbeat paths are implemented.
  No hosted/HA claim is made.
- Uncertain-effect operations keep V1 reclaim-on-retry semantics; proving no-effect is limited to registered
  atomic-transaction operation scopes and their hooks.
- The management API's existing heartbeat behavior is unchanged; proxy, memory, and worker claims gain the shared
  capability as their implementations land.
- Existing ledger rows without an operation scope remain untouched and out of reconciliation.
- `reconciling` and `failed_terminal` rows are fenced from fresh claims and surfaced as typed 409 responses rather than
  replayed; the down migration cannot discard unresolved rows.
- Rollout order: migration first, then reader/writer code for the new columns and states, then enabling the worker. The
  reconcile task stays disabled until (a) its hooks and contract-registry row exist AND (b) all affected readers (API,
  memory, proxy, and worker adapters) support the new `reconciling` and `failed_terminal` states and map them to the
  specified 409 outcomes (`in_progress`/`terminal_failed`), never a 503 from an older adapter.

## References

- [GAP-001 gap register](../architecture-v2/18-gap-register.md) and [V1 completion matrix](../architecture-v2/39-v1-completion-matrix-2026-12-06.md) (C8e)
- [`idempotency-operation.v1` contract registry row](../architecture-v2/03-contract-registry.md)
- [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md), [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md), [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md), [ADR-0105](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0105-worker-enqueue-durable-outbox.md)
- `packages/ibex_idempotency/src/ibex_idempotency/ledger.py`, `packages/idempotency/ledger.go`, `services/api/app/idempotency.py`, `services/proxy/internal/bootstrap/wire.go`
