# `packages/evidenceoutbox`

Tenant/evidence-scoped transactional outbox and durable evidence writer contracts.

## Contract and ownership

This is a shared package, not a deployable process. Consumers must preserve its tenant, authorization, error, and fail-closed boundaries; do not copy security-sensitive helpers into a service. Current implementation entry points include `doc.go`, `relay.go`, `relay_backoff_test.go`, `relay_unit_test.go`, `schema_compat_test.go`, `store.go`.

Status is **implemented in this repository** when source and tests are present; this README does not claim hosted production readiness. Changes that alter a cross-service contract require an ADR, consumer updates, and negative/tenant-isolation tests.

Before a claimed row reaches a projection sink, the relay validates its tenant, event, aggregate, schema, payload, and digest identity. Invalid rows are not delivered; they enter the existing failed/poison path so integrity failures remain observable and recoverable rather than becoming silent sink writes.

## Relay retry-state semantics

- A projection cleanup obligation is stored in the durable `projection_cleanup_pending` boolean (`OutboxRow.ProjectionCleanupPending`, migration `000089`) rather than inferred from `last_error` text.
- A cleanup-pending error (`ErrProjectionCleanupPending`) sets the flag and keeps the row `failed` to retry even at or above `MaxAttempts`. A retryable failure on a flagged row also stays `failed` at the ceiling.
- A permanent failure still poisons immediately. A terminal tombstone decision clears the flag because compensation completed; other permanent failures preserve it. Successful delivery clears the flag.
- `ProcessBatch` isolates each claimed row: a per-row acknowledgement or mark-failure error is recorded and the remaining claimed rows are still processed. Context cancellation stops the remaining rows without marking them failed. The batch returns the joined errors, and its counters include only settled rows.
- `RelayBatchResult.CleanupPending` is the subset of `Failed`/`Poisoned` rows settled in that batch whose committed failure row still carries `projection_cleanup_pending = true`. It is counted only after `mark_failure` commits (persist-then-count): delivered, tombstone-cleared, mark-failure, stale-ack, and canceled rows do not count, while a non-tombstone permanent failure that preserves the flag does.

## Verification

From the repository root:

```bash
go test ./packages/evidenceoutbox/...
```

If this package has no direct Go test files, run the owning service’s prescribed test target and keep the package contract covered by a consumer test.
