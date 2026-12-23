---
title: "ADR-0101: Durable worker usage-export outbox and query-level dedupe"
description: "Architecture decision record 0101: settle worker extraction usage and a dedicated PostgreSQL usage-export outbox event in one transaction, deliver it through a least-privilege reconciler, and deduplicate ClickHouse usage facts exactly at query semantics."
adrId: "0101"
status: "Accepted"
date: "2026-12-20"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Accepted" date="2026-12-20" id="0101"}
::

# ADR-0101: Durable worker usage-export outbox and query-level dedupe

- **Status:** Accepted
- **Date:** 2026-12-20
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Related:** `engineering/architecture-v2/39-v1-completion-matrix-2026-12-06.md` (GAP-006, C8c), `engineering/architecture-v2/18-gap-register.md` (GAP-006), `engineering/architecture-v2/03-contract-registry.md` (`budget-reservation.v1` provisional)
- **Depends on:** [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md) (tenant RLS and capability-role model)

## Context

GAP-006 remains open/provisional: proxy admission and worker extraction use durable `hard_cap` reservation
rows, but worker extraction usage is not exported to `ibex.usage_facts`. `services/worker/app/budget_ledger.py`
finalizes the reservation in one PostgreSQL transaction; no ClickHouse write shares that transaction. The
existing proxy producer (`packages/billing/factwriter.go`) writes frozen estimates into `ibex.usage_facts` and
correctly warns that its retries can double-count because that ClickHouse table has no idempotency key.

`ibex.usage_facts` is a plain `MergeTree()` partitioned by month with `ORDER BY (org_id, agent_id, occurred_at)`.
It has no unique/dedupe key. Its completeness vocabulary is `partial | complete`; the reservation ledger uses
`complete | estimated`. `run_budget_spent_rollup` sums `estimated_cost_cents` per active budget period and
`usage_facts`-backed queries read the table without dedupe. Existing durable outboxes are scope-specific:
`evidence_outbox` is evidence-only with a ClickHouse sink that relies on `ReplacingMergeTree` identity
`(org_id, event_id, aggregate_seq)`, and `memory_lifecycle_outbox` is memory-lifecycle-specific. Neither is a
usage outbox, and the evidence outbox must not be coupled to billing usage.

A worker-only best-effort ClickHouse write cannot be made sound: a crash after PostgreSQL finalization loses
settled spend, and a retry after an uncertain ClickHouse send double-counts spend. The supervisor authorized the
durable option (B): an atomic PostgreSQL usage-export outbox event delivered by a least-privilege reconciler,
with exact dedupe of worker events at ClickHouse query semantics while legacy usage rows remain unchanged.

## Decision

**1. Atomic settlement and dedicated PostgreSQL outbox.** Migration `000081_usage_export_outbox` creates
`ibex_core.usage_export_outbox` and adds nullable claim-time fields (`provider`, `model`, `rate_card_version`) to
`ibex_core.budget_reservations` for new claims. Those fields are populated from the matched claim-time rate card
on `claim`/`reset` and loaded back from the reservation row, so finalize/replay do not depend on caller state;
pre-existing reservation rows are not backfilled. In the same PostgreSQL transaction that moves a reservation
from `claimed` to `finalized`, `PostgresBudgetLedger.finalize` inserts one immutable usage-export event (only when
the durable claim-time fields are present and the organization is not cancelled/deleted). The reservation update
and outbox insert commit or roll back together. A replayed finalize of an already-finalized claim returns the
existing settlement without inserting another event.

**2. Event identity and payload.** The event has a stable deterministic identity derived from the immutable
reservation settlement: `event_id = uuid5(uuid.NAMESPACE_URL, "ibex:usage-export:v1:<org_id>:<reservation_id>:<finalized_version>")`,
where `finalized_version` is `claim.version + 1`, and `request_id = str(event_id)` for the usage-facts projection.
The outbox row carries every immutable `UsageFact` field needed for delivery: `org_id`, `agent_id`, `request_id`,
`provider`, `model`, `original_model`, `fallback_model`, `fallback_reason`, `input_tokens`, `output_tokens`,
`total_tokens` (checked `input + output`), `estimated_cost_cents` (the settled reservation amount measured from
claim-time rates or the stored estimate), `rate_card_version` (the durable claim-time published card version),
`completeness`, and `occurred_at` (settlement time, stored once). Worker extraction has no fallback metadata, so
`original_model`/`fallback_model` are explicitly NULL and `fallback_reason` is `''`; bounds and validation mirror
`packages/billing/factwriter.go:294-393` (non-empty ids/provider/model/rate-card version, lengths, non-negative
tokens/cost, `total_tokens == input + output`, completeness in `partial | complete`). `actual_cost_cents` is not set
by this slice; it remains NULL without an authoritative provider invoice source. No prompt, memory, or other
content is stored or logged.

**3. Completeness mapping.** Reservation `complete` (provider usage and stored rates settled the amount) maps to
usage-facts `complete`. Reservation `estimated` (estimate fallback, including absent provider usage) maps to
usage-facts `partial`. The mapping is explicit in the outbox and tested; no other value is accepted.

**4. Finalize failure handling and legacy reservations.** In the worker extraction path, a retryable
`BudgetLedgerUnavailableError` from finalize/outbox is retried in place against the existing claim and completed
provider result with bounded exponential delays plus jitter; admission and the provider call are not repeated for that
recovery path. Only after the bounded in-place retries are exhausted does it propagate as
`ExtractionTransportError`, leaving the claim under the existing lease fence for the reaper/retry. Permanent
claim-closed failures are logged with sanitized fields and leave the claim for the reaper. An invalid usage fact
for a new claim fails the finalize transaction before commit: it raises a ledger error, rolls back both the
reservation settlement and the outbox insert together, and leaves the claim unfinalized for the reaper rather than
committing a settlement with no durable event. Atomic finalize takes the org advisory lock before locking the
reservation row, serializing with the org-deletion purge so a concurrent finalize cannot commit an orphan outbox
row after erasure or deadlock against the agent cascade. Tests cover in-place settlement retry with a live claim
lease, rollback on outbox insertion failure, invalid-payload rollback, and the permanent behavior. For legacy reservations whose durable `provider`/`model`/`rate_card_version` are NULL (claimed before
this migration), or pre-migration finalized rows, finalize settles/replays the reservation under the existing
rules without emitting an outbox event and logs a sanitized `usage_export_legacy_skipped` marker; no payload is
invented or backfilled. New claims persist all three claim-time fields and finalize emits an event unless the
organization is cancelled/deleted.

**5. Outbox lifecycle, least-privilege claim/retry/poison, and delivery fence.** The outbox is RLS-enabled and
forced with an org-visible policy (`USING`/`WITH CHECK` `ibex_core.rls_org_visible(org_id)`). `ibex_app` receives
only `INSERT` (the atomic finalize path) and no SELECT/UPDATE/DELETE. A new NOLOGIN, NOINHERIT capability role
`ibex_usage_export` is granted only to `ibex_worker`; all other capabilities are explicitly revoked and the role
is denied service/purge/app identities. `services/worker/app/db.py` adds the corresponding pinned transaction
scope (`session_as_usage_export`, `SET LOCAL ROLE ibex_usage_export`). `SECURITY DEFINER` claim/mark/ack/begin
functions are owned by `ibex_service`, use `SET search_path = ibex_core, pg_temp`, revoke all from PUBLIC and
`ibex_app`, grant execute only to `ibex_usage_export`, and enforce bounded batch/lease arguments and
tenant+attempt fencing. Atomic finalize and the org-deletion purge both take the same org advisory transaction
lock before their row DML, so finalize commits its outbox row before the purge deletes it or observes the
organization inactive and aborts; delivery's per-event `begin_delivery` below takes that lock as well.
Statuses are `pending`, `in_flight`, `failed`, and terminal `poison`; successful delivery
deletes the outbox row in the locked delivery transaction, so no delivered-row backlog accumulates:
- `usage_export_outbox_claim_pending(p_limit, p_lease_seconds)` selects `pending`/`failed` rows whose
  `available_at <= NOW()`, plus stale `in_flight` rows whose lease expired (`locked_until <= NOW()`), **excludes
  cancelled/deleted organizations**, marks `in_flight`, increments `attempts`, sets `locked_until = NOW() + lease`,
  and returns at most `p_limit` ordered events with `FOR UPDATE SKIP LOCKED`; the delivery task calls it with
  `p_limit = 1` once per row so a deadline or cancellation cannot mark unattempted rows `in_flight` or burn their
  retry budget;
- per event, `usage_export_outbox_begin_delivery(event_id, org_id, attempts)` runs in a transaction pinned to the
  event's org: it takes the same `pg_advisory_xact_lock(hashtext(org_id::text))` used by the org-deletion saga,
  locks the outbox row `FOR UPDATE`, verifies the organization is not cancelled/deleted (`organizations.deleted_at
  IS NULL AND status <> 'cancelled'`) and the row is `in_flight` with matching `attempts`; if the org is inactive it
  deletes any matching outbox row and returns false so no ClickHouse write occurs;
- `usage_export_outbox_ack_delivered` deletes the row after a successful ClickHouse insert, guarded by
  `(event_id, org_id, attempts)` and `in_flight`; `usage_export_outbox_mark_failure` transitions to `failed` with
  bounded exponential jitter or terminal `poison`, guarded the same way; a stale claim ack fails harmlessly
  (ClickHouse identity dedupe prevents double-count);
- only HTTP `2xx` is accepted as delivery success. HTTP redirects (`3xx`), rollout/timeout statuses
  (`404/408`), `429`, and `5xx` are transient and retry with bounded exponential jitter up to the
  eight-attempt budget before becoming `poison`; rejected ClickHouse credentials (`401`/`403`) are a global
  configuration error that aborts the delivery run as a sanitized auth failure without marking the row `failed` or
  `poison` (the claimed row remains reclaimable after its lease so no usage data is deleted); deterministic
  payload/schema rejection (for example `400`/`422`) becomes `poison` immediately. Malformed ClickHouse DSNs are
  validated before any row is claimed, so a configuration error leaves committed rows pending and still runs poison
  pruning instead of poisoning the worklist; per-row client URL and transport failures are sanitized transient
  failures so one row cannot spin `in_flight` indefinitely. Poison rows are terminal, excluded from claims, surfaced through
  sanitized failure/poison logs, an outcome counter, and a degraded task status, and pruned after a bounded 30-day
  inspection window by a maintenance prune function (the SQL function clamps any cutoff to at least 30 days in the
  past, before the 13-month retention class); the PostgreSQL prune runs independently of ClickHouse configuration,
  and org deletion removes poison rows immediately. Error storage is a short sanitized code/reason only, never
  payload content or credentials.

A crash after commit leaves the event `pending`; a crash after a ClickHouse insert before ack leaves it `in_flight`
until lease expiry, after which the same `event_id` is reclaimed and redelivered. Delivery is at-least-once, made
non-double-counting by the ClickHouse query dedupe below; no exactly-once claim is made. The outbox has no FK to
organizations/agents; org deletion explicitly deletes all of its rows for the org, preventing post-deletion
resurrection. The per-event transaction holds the org advisory lock through the ClickHouse insert; cancellation
or a Celery soft-limit exception is delayed until the in-flight `asyncio.to_thread` insert finishes, so org
deletion cannot complete its absence check while a delivery insert can still commit (tested against real
PostgreSQL on Python 3.12).

**6. ClickHouse migration/projection and exact query-level dedupe of worker events.** ClickHouse migration
`000007_usage_fact_events` creates `ibex.usage_fact_events` with the `usage_facts` columns plus `event_id UUID` and
`received_at`, stored as `ReplacingMergeTree(received_at)` with `PARTITION BY toYYYYMM(occurred_at)` and
`ORDER BY (org_id, event_id)` so the stable `(org_id, event_id)` identity is both the storage key and the `FINAL`
dedupe key. The legacy `ibex.usage_facts` table and proxy producer are unchanged; no rows are rewritten or
backfilled, and the legacy table has no dedupe key. The client-supplied legacy `request_id` is therefore **not**
used as a cross-row dedupe key: every legacy row remains visible unchanged in the effective view, including rows
that reuse a client `request_id`, so legacy sums/counts are preserved. The view `ibex.usage_facts_effective`
unions all legacy rows with worker events read through `FINAL`, which deduplicates exact `(org_id, event_id)`
rows at query time without relying on background `ReplacingMergeTree` merges (including across partitions under
the ClickHouse 24.8 default `do_not_merge_across_partitions_select_final = 0`); legacy rows are never collapsed.
`actual_cost_cents` and every other usage column are preserved. The view expression validated against ClickHouse
24.8.14.39 is:

```sql
CREATE VIEW IF NOT EXISTS ibex.usage_facts_effective AS
SELECT
    request_id, org_id, agent_id, provider, model,
    original_model, fallback_model, fallback_reason,
    input_tokens, output_tokens, total_tokens,
    estimated_cost_cents, actual_cost_cents, rate_card_version,
    completeness, occurred_at
FROM ibex.usage_facts
UNION ALL
SELECT
    request_id, org_id, agent_id, provider, model,
    original_model, fallback_model, fallback_reason,
    input_tokens, output_tokens, total_tokens,
    estimated_cost_cents, actual_cost_cents, rate_card_version,
    completeness, occurred_at
FROM ibex.usage_fact_events FINAL
```

A `LIMIT 1 BY org_id, event_id` subquery over `FINAL` was rejected during review: ClickHouse 24.8's analyzer does
not push the outer tenant/time predicates below `LimitBy`, so an unrelated tenant's worker events consume the
reader's `max_rows_to_read` budget (verified with `EXPLAIN indexes = 1` and a 20,000-row org-B workload). `FINAL`
over the `(org_id, event_id)` sorting key and direct `occurred_at` partitioning keep exact dedupe while pruning
both tenant and time predicates. All affected reads use the view: the worker budget rollup, the API usage-query
templates, and platform ingestion lag. Every query keeps explicit
`org_id` predicates (ClickHouse has no RLS). Tests cover redelivery, legacy rows with repeated request ids,
legacy/worker request-id collisions, cross-partition worker duplicates, `actual_cost_cents` preservation, cross-org
isolation, and tenant/time read-budget pruning with 20,000 unrelated-org events.

**7. Delivery worker, org deletion, and retention coverage.** A new maintenance Celery task
(`ibex.worker.billing.deliver_usage_export`, recorded with the other billing maintenance names/routes/beat) connects
with `session_as_usage_export`, claims bounded batches, uses the per-event begin/deliver/ack sequence, inserts
validated events into `ibex.usage_fact_events` over the existing ClickHouse HTTP path with explicit `org_id`, and
settles each event as deleted/failed/poison. Missing ClickHouse configuration leaves committed outbox rows in
PostgreSQL for retry and still runs PostgreSQL poison pruning. Malformed ClickHouse DSNs are rejected before any
outbox row is claimed, so a configuration error cannot poison the worklist. `usage_fact_events` is added to the organization-deletion ClickHouse allowlists
(`services/worker/app/tasks/org_deletion_stores.py`) with exact `org_id` parameterized mutation/count-verification
queries so tenant erasure removes worker usage facts alongside `usage_facts`; the org-deletion PostgreSQL purge
also deletes `usage_export_outbox` rows for the org as `ibex_purge` (column-scoped `SELECT(org_id), DELETE` grant),
and the org-deletion ClickHouse stage holds the same org advisory lock while mutating/verifying so pending or
in-flight outbox delivery cannot re-create usage after the deletion receipt. The existing configured 13-month
retention window (`services/worker/app/retention.py` and `services/worker/app/tasks/maintenance.py`) also covers
`usage_fact_events`: partition discovery reads both `usage_facts` and `usage_fact_events` from `system.parts`, and
`drop_month` validates the six-digit partition id and drops the partition from each table that actually contains
it (table names remain literal allowlisted constants). Tests cover both tables during discovery/drop, a missing
partition on one table, exact org-scoped deletion/count verification for both usage tables, and pending/in-flight
outbox rows across org deletion and post-deletion delivery attempts. All runtime `usage_facts` surfaces are
accounted for: legacy proxy writer (unchanged), new worker outbox projection, worker budget rollup, API usage-query
templates, platform ingestion lag, organization deletion, and retention partition sweep.

## Options Considered

1. **Best-effort ClickHouse write after finalize, reusing the proxy fact writer.** Smallest diff, but loses settled
   spend on crash and can double-count on retry because `usage_facts` has no idempotency key. Rejected.
2. **Reuse `evidence_outbox`/relay.** Evidence is scope- and role-bound, default-off, and its sink dedupe key/TTL
   semantics are evidence-specific. Coupling billing usage to it would violate least privilege and broaden scope.
   Rejected.
3. **Atomic reservation update + dedicated usage outbox, least-privilege reconciler, exact ClickHouse query
   dedupe of worker events.** Preserves proxy behavior and existing legacy rows, gives durable committed work and
   replay-safe delivery, and makes duplicate worker-event counting impossible at read/rollup semantics without a
   background-merge assumption. Accepted.

## Consequences

- PostgreSQL becomes the durable source for worker usage-export work; ClickHouse remains a projection, never the
  authority. Delivery is at-least-once with exact dedupe at query semantics; physical duplicate worker rows may exist
  in `usage_fact_events` until merges, but queries/rollups count each `(org_id, event_id)` worker event once.
  Legacy `usage_facts` rows are preserved individually and are never deduplicated by client `request_id`.
- Existing `usage_facts` rows and proxy writes remain unchanged. Legacy finalized/claimed worker reservations
  without durable claim-time fields settle without an outbox event and log a sanitized marker; they are not
  backfilled.
- Organization deletion removes `usage_fact_events` rows for the deleted org with the other ClickHouse tables and
  removes `usage_export_outbox` rows for that org; the shared org advisory lock and active-org check prevent
  post-deletion delivery resurrection. The new ClickHouse table has no TTL, like `usage_facts`, and is covered by
  the same configured 13-month partition-retention sweep. Delivered outbox rows are removed on ack; terminal poison
  rows are inspected/logged and pruned after a bounded 30-day window, well inside the 13-month retention class.
- GAP-006 remains `open`/`provisional`: worker export covers eligible new `hard_cap` reservations with claim-time
  provider/model/rate-card fields, while legacy rows without those fields produce no outbox event and incomplete
  extraction export remains open. Actual provider cost reconciliation, broader operation rollout, hosted/HA
  evidence, and independent acceptance are not claimed by this slice. `actual_cost_cents` remains NULL.
- ClickHouse 24.8.14.39 was verified to accept the `ReplacingMergeTree` table, `FINAL` view, and direct
  `occurred_at` partition pruning above; `EXPLAIN indexes = 1` and a 20,000-event unrelated-org read-budget
  workload confirm tenant and time predicate pushdown. Migration/integration tests cover exact worker-event
  query-level dedupe and legacy row preservation; if those proofs regress, this slice must stop before landing
  unsafe DDL and record the remaining technical blocker.

## Rollout / Migration Plan

Apply PostgreSQL migration `000081` then ClickHouse migration `000007`; deploy the updated worker task/code and
query templates. The new outbox is additive; existing proxy writes and existing `usage_facts` rows are untouched.
Production rollback is the operational disable path (stop the delivery task, leave committed outbox rows for
replay, and do not drop the outbox while undelivered or poison rows exist). The PostgreSQL down migration refuses
while any `usage_export_outbox` row exists, using the repository's `row_security = off`/lock guard pattern. It
leaves cluster-global role membership intact when `DROP ROLE` fails because another database still depends on
`ibex_usage_export`, so rolling back one database does not break another. The
ClickHouse migration follows the existing forward-only convention and its down file drops the view/table only in
an empty development/test database; production data rollback is not a supported migration operation.

## References

- [GAP-006 gap register](../architecture-v2/18-gap-register.md) and [V1 completion matrix](../architecture-v2/39-v1-completion-matrix-2026-12-06.md) (C8c)
- [budget-reservation.v1 contract registry row](../architecture-v2/03-contract-registry.md) (provisional)
- [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md)
- `packages/billing/factwriter.go`, `services/worker/app/budget_ledger.py`, `services/worker/app/tasks/billing_reconcile.py`
- `infra/migrations/clickhouse/000005_usage_facts.up.sql`, `packages/evidenceoutbox/clickhousesink/sink.go`
