---
title: "ADR-0105: Durable worker-enqueue outbox and uncertain-effects policy"
description: "Architecture decision record 0105: make worker extraction enqueue atomically finalize the idempotency ledger with a durable PostgreSQL outbox row, dispatch asynchronously through a least-privilege task, and state the at-least-once and uncertain-effects limits explicitly."
adrId: "0105"
status: "Accepted"
date: "2026-12-29"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-29" id="0105"}
::

# ADR-0105: Durable worker-enqueue outbox and uncertain-effects policy

- **Status:** Accepted
- **Date:** 2026-12-29
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Related:** `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` (GAP-001, C8e), `engineering/architecture-v2/18-gap-register.md` (GAP-001), `engineering/architecture-v2/03-contract-registry.md` (`idempotency-operation.v1`), [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md), [ADR-0104](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0104-idempotency-lease-heartbeat-and-reconciliation.md)
- **Depends on:** [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md) (G0 idempotency contract), [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md) (RLS and capability-role model), [ADR-0104](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0104-idempotency-lease-heartbeat-and-reconciliation.md) (operation scope and reconcile hook)

## Context

`POST /internal/extraction/enqueue` currently claims an idempotency key, dispatches to Celery, and finalizes the
ledger afterwards. A dispatch succeeds but finalize fails, so the route returns 503 even though the task was already
published; a client retry then re-runs admission/dispatch rather than replaying a committed result. The boundary is
dispatch-then-finalize, and GAP-001 records that gap as an open residual.

A durable PostgreSQL outbox can make admission and finalize atomic, but a Celery publish cannot join a PostgreSQL
transaction. The accepted outcome is at-least-once dispatch with an honest uncertain-effects statement, not an
exactly-once claim.

This ADR is a decision record, not implementation evidence. GAP-001 and GAP-006 remain open; no hosted/HA claim is
made. Acting owner across G0 roles is Elshaday Mengesha (@Rick1330); no independent reviewer is named (D1 open).

## Decision

**1. Atomic claim, outbox insert, and finalize.** `POST /internal/extraction/enqueue` becomes: claim the idempotency
key, then in one org-scoped PostgreSQL transaction insert a durable outbox row **and** finalize the ledger to a 202
response containing a pre-generated `task_id`, then commit, then attempt a best-effort inline Celery dispatch; a beat
dispatcher retries pending rows. After commit, a dispatch failure does not change the response: 202 means durably
admitted (pending dispatch), not "task is running". A failed finalize or outbox write rolls the transaction back and
returns 503; an ambiguous committed transaction replays the stored 202 on retry. This is an explicit contract change
from the current dispatch-then-finalize behavior, which returns 503 if finalize fails after dispatch.

**2. Durable outbox schema and privileges.** Migration expected `000091_worker_enqueue_outbox` (after `000090`) creates
`ibex_core.worker_enqueue_outbox` keyed by `task_id UUID PRIMARY KEY`, with `org_id`, `agent_id`, `session_id`,
`dedupe_key`, `request_hash`, a bounded-size `payload JSONB`, `status` in `pending|in_flight|failed|poison`,
`attempts`, `available_at`, `locked_until`, `last_error` bounded to 256 sanitized characters, and timestamps, plus a
unique constraint on `(org_id, agent_id, dedupe_key)` and `request_hash`. **Replay identity is held by the unresolved
outbox row.** While a non-acked row (`pending`, `in_flight`, `failed`, or `poison`) exists, the request path looks it
up by `(org_id, agent_id, dedupe_key)` when the ledger's 24-hour finalized sweep has already removed the ledger replay
row: the same `request_hash` replays the stored 202 body (`task_id`) without creating a fresh claim or outbox row, and
a different `request_hash` returns the existing 409 conflict. Only after the row is acked, pruned, or explicitly
abandoned does normal fresh-claim behavior resume. Finalized ledger retention is therefore unchanged (ADR-0104), and
the replay promise holds for the whole life of the outbox row, including the 30-day poison-recovery window. The
table is RLS-guarded with an org policy; the request path inserts as `ibex_app` with `INSERT` only. A
least-privilege NOLOGIN capability role `ibex_enqueue_dispatch` is granted only to `ibex_worker`.
`SECURITY DEFINER` claim, begin-delivery, ack, mark-failure, prune, and requeue functions are owned by `ibex_service`
with bounded arguments and a fixed `search_path`. Delivery uses a per-row lease/attempt fence, `FOR UPDATE SKIP LOCKED`,
bounded limits, an organization-active check, and the org advisory lock shared with org deletion. The prune cutoff is
clamped to at least 30 days. A poison row keeps its bounded `payload` during a 30-day poison-retention/recovery window
(bounded payload, RLS/role-protected, never logged) rather than scrubbing immediately; the payload is scrubbed to `{}`
only when the row is pruned after the 30-day floor or when an operator explicitly abandons the row, and an active legal
hold defers prune/scrub until the hold clears. A bounded least-privilege operator/admin capability function
`worker_enqueue_outbox_requeue(task_id, org_id)` (executed under the dispatch capability role's function grants,
`SECURITY DEFINER` owned by `ibex_service`, bounded args) may move a poison row back to `pending` with attempts reset
and `available_at = now()` before it is pruned; a same-key HTTP retry still replays the stored 202 and does not
redispatch. `ibex_purge` removes rows for organization deletion.

**3. At-least-once dispatch, not exactly-once execution.** A crash after broker publish but before ack redelivers the
same `task_id`; retries use exponential backoff with jitter capped at 1 hour, to a terminal `poison` state after 8
attempts. The maximum retry span is therefore bounded by the 8-attempt cap; the exact base/curve constants are
implementation configuration and are logged in the ADR implementation PR. Poison is terminal for automatic retries;
recovery is an operator `worker_enqueue_outbox_requeue` call or a new idempotency key. Consumer duplicate risk is
bounded by the existing per-turn memory idempotency keys/pointer, but a duplicate provider call in the redelivery
window is explicitly accepted and not claimed away. No payload appears in logs, errors, or events; payload is retained
only until dispatch/ack/prune (or the 30-day poison-retention window while a poison row awaits requeue/abandon), subject
to legal hold.

**4. Dispatcher task.** Add `ibex.worker.extraction.dispatch_worker_enqueue`, registered in the task names, routes,
and beat schedule with a contract-registry event row. It processes bounded batches, performs per-row
begin/deliver/ack/failure transitions, and emits sanitized metrics/counters for pending, dispatched, failed, and poison.
The `worker.extraction.enqueue` reconcile hook (ADR-0104) is registered only after the atomic finalize+outbox change
lands.

**5. Preserved behavior and explicit non-claims.** Preserve the existing conflict/changed-body 409 behavior, key
validation, and tenant scoping. This ADR does not claim exactly-once Celery or provider execution; hosted/HA and
independent acceptance are out of scope.

## Consequences

- A committed 202 means durably admitted with pending dispatch, not that the task is running; dispatch can be delayed
  by the beat dispatcher.
- A pre-commit failure is a clean 503 with no outbox row; an ambiguous commit replays the stored 202.
- Redelivery can duplicate a task delivery and, in a bounded window, a provider call; that limit is explicit.
- Poison rows keep their bounded payload for a 30-day recovery window (never logged) and are scrubbed to `{}` on prune
  or explicit operator abandon, with legal hold deferring prune/scrub; an operator can requeue a poison row via
  `worker_enqueue_outbox_requeue(task_id, org_id)` before prune, while a same-key HTTP retry still replays the stored
  202 without redispatch.
- While any non-acked outbox row exists, that row is the replay identity even after the 24-hour finalized-ledger sweep;
  the same key and request hash continue to replay 202, a changed body is 409 conflict, and no new claim/outbox row is
  created until the row is acked, pruned, or explicitly abandoned. Finalized ledger retention in ADR-0104 is unchanged.
- Retries are bounded to 8 attempts with exponential backoff plus jitter capped at 1 hour; poison is terminal for
  automatic retries, and recovery requires operator requeue or a new idempotency key.
- The new table and capability role extend organization deletion, legal-hold-aware cleanup, and retention; the down
  migration and rollback follow the repository migration conventions.
- GAP-001 remains open; this record is not evidence of implementation, and no hosted/HA claim is made.

## Implementation note

Migration `000091_worker_enqueue_outbox` was already taken in the migration
chain, so the database surface above is implemented as
`000102_worker_enqueue_outbox`. The semantics of the decision are unchanged: the
table, indexes, RLS policy, grants, the `ibex_enqueue_dispatch` capability role,
the six bounded dispatch functions, the replay lookup definer (D1), and the
forensics-preserving down refusal all match the text above. Phase 1 slice 1
lands only this database surface; the HTTP enqueue path, Celery dispatcher task,
reconcile hook, and contract-registry row are later slices.

Two implementation details narrow the decision text above, without changing it.
First, `worker_enqueue_outbox_prune_poison` prunes by deleting the poison row
after the 30-day SQL floor (payload erased, replay key released), matching
`000081_usage_export_outbox_prune_poison`. No scrubbed-to-`{}` tombstone row is
retained. Second, no operator "abandon" primitive exists in this slice: the
bounded operator recovery function is `worker_enqueue_outbox_requeue`, and the
explicit-abandon path (including whether it should scrub to a retained tombstone
versus delete) plus any related scrub/abandon API is deferred to a later slice
change that would need its own migration and decision record.

Phase 1 slice 2 lands the dispatcher side: `services/worker/app/enqueue_dispatch.py`
and the maintenance task `ibex.worker.extraction.dispatch_worker_enqueue`
(`services/worker/app/tasks/enqueue_dispatch.py`, registered in task names,
routes, the beat schedule, and the contract-registry events row). The dispatcher
claims one row at a time via `claim_pending(limit=1, lease=60s)` for at most 8
rows per batch, validates the stored payload as the full normalized task kwargs
encoded as compact UTF-8 JSON no larger than 1 MiB (object with `org_id`,
`agent_id`, `session_id`, and normalized `turns`, matching the row columns), and
performs begin/deliver/ack-or-failure transitions in one
`ibex_enqueue_dispatch` transaction per row. Retry delays use base 30s, cap
3600s, a jitter fraction of 0.25, and a terminal poison state at 8 attempts; the
task soft limit is 120s and the hard limit is 180s. The request path's inline
dispatch after commit remains best-effort and does not ack the outbox row, so
the same `task_id` may be published by the request path and again by the beat
dispatcher before the ack; at-least-once dispatch is the accepted limit. The
dispatcher batch also prunes poison rows past the 30-day floor.

Phase 1 slice 3 registers the `worker.extraction.enqueue` reconcile hook in
`services/worker/app/idempotency_reconcile.py` (`DEFAULT_RECONCILE_HOOKS`)
using the shared release hook, with no custom verifier (least-privilege
invariant). The invariant is that atomic outbox insert plus finalize means a
reconciling or expired `worker.extraction.enqueue` ledger row proves no outbox
row committed; finalized rows are not claim candidates, and the outbox row
lookup remains the replay identity. Pre-slice-2 legacy
`worker.extraction.enqueue` rows used dispatch-then-finalize, so an expired
claimed row may coexist with an already-published task: registering the hook
accepts at-least-once redelivery for those historical rows, bounded by the
existing extraction per-turn idempotency (decision §3). `chat.completion` and
`session.terminate` stay unregistered (ADR-0104 §4). GAP-001 remains open.

## References

- [GAP-001 gap register](../architecture-v2/18-gap-register.md) and [V1 completion matrix](../architecture-v2/39-v1-completion-matrix-2026-12-06.md) (C8e)
- [`idempotency-operation.v1` contract registry row](../architecture-v2/03-contract-registry.md)
- [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md), [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md), [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md), [ADR-0104](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0104-idempotency-lease-heartbeat-and-reconciliation.md)
- `services/worker/app/tasks/`, `services/worker/app/idempotency_ledger.py`, `packages/ibex_idempotency/src/ibex_idempotency/ledger.py`
