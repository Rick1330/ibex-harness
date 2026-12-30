---
title: "Evidence relay daemon and session-fence authority (local, default-off)"
description: "Proposed record for the first deployable evidence relay process: an explicitly gated, least-privilege daemon that authoritatively rejects tombstoned or stale-version evidence using a PostgreSQL session fence."
---

::decision-banner{status="Proposed" date="2026-10-19" id="0085"}
::

# ADR-0085: Evidence relay daemon and session-fence authority (local, default-off)

- **Status:** proposed for owner review; `implemented-local` in issue [#1002](https://github.com/Rick1330/ibex-harness/issues/1002). This ADR is not an acceptance record and GAP-011 remains open.
- **Date:** 2026-10-19
- **Owners:** Evidence/Operations + Platform/Data + Security/Privacy; Rick1330 acting across roles; no independent reviewer named.
- **Scope:** a single deployable evidence relay process, its default-off feature gate, its least-privilege PostgreSQL identity, and its authoritative session fence check
- **Supersedes:** none; narrows the accepted `evidence-relay-sink.v1` shape (decision 21) from "library only" to "library plus a local, default-off daemon" without accepting a new contract.

## Context

The accepted `evidence-relay-sink.v1` contract shape (decision 21, 2026-10-10) fixes PostgreSQL as the evidence/outbox authority and ClickHouse as a non-production projection pilot. Until this change the repository had only the `packages/evidenceoutbox` library: `NewRelay` was invoked by tests, and the pilot was "default-disabled by the absence of a runtime daemon", not by a tested flag. The gap register recorded that the shared relay "still has no production daemon/feature gate or tenant/agent allowlist" (GAP-005/GAP-011 finding).

That left two unresolved problems for the security-sensitive relay path:

1. There was no way to run the relay as a bounded process with a least-privilege identity, so the retry/poison/shutdown semantics could not be exercised outside unit tests.
2. There was no authoritative, deployment-real fence check. The producer reads the PostgreSQL session lifecycle row, but nothing in a relay process verified the same row before projecting, which is the tombstone/version race GAP-005 and GAP-011 describe.

## Decision

### 1. Add `services/relay` as a deployable process, default off

`services/relay` follows the existing Go service layout (`cmd/relay` entrypoint, `internal/{bootstrap,config,fence}`). The process is inert unless `IBEX_RELAY_ENABLED=true` (default `false`); a disabled daemon with valid configuration logs a documented reason and exits `0` (configuration, including the required explicit `IBEX_ENV`, is validated before the gate, so an invalid environment fails closed first). Enabling it requires both a PostgreSQL DSN and a ClickHouse DSN — startup fails closed (`exit 1`) rather than degrading to a partial runtime. When enabled, a missing or unreachable dependency is a fatal startup error, not a silent fallback.

The runtime loops claim → fence-check → deliver (ClickHouse pilot sink) → finalize, recovers stale in-flight claims, retries with bounded jittered backoff, and dead-letters permanent failures. Shutdown stops claiming, drains the in-flight batch, and stops reporting readiness before closing dependencies; claims abandoned by an interrupted batch are left to the loop's stale-recovery window on restart rather than released at shutdown (releasing them would also reset claims owned by other relay instances). Dependency spans are emitted through the shared OpenTelemetry setup.

### 2. Least-privilege PostgreSQL identity pinned per connection

The daemon connects as a login role and pins `ibex_evidence_relay` per connection via the PostgreSQL startup option `options=-c role=ibex_evidence_relay` (supported for both URL and keyword DSN forms; an existing `options` value is merged or rejected, never overwritten). The daemon asserts `current_user = ibex_evidence_relay` at startup and fails closed otherwise.

`ibex_evidence_relay` remains `NOLOGIN`, is not granted to `ibex_app`, and has no direct table access. Its table-bearing capabilities are `EXECUTE` on the relay outbox helpers and the session fence helper (later also the invoker RLS predicate helpers, which expose no data). The role's membership grant from a login role is a deployment prerequisite, not a repository grant.

### 3. Authoritative session fence via a `SECURITY DEFINER` function

Migration `000047_relay_fence_checker` adds `ibex_core.evidence_outbox_check_session_fence(p_org_id, p_resource_id, p_resource_ver)`, owned by `ibex_service`, `STABLE SECURITY DEFINER`, returning `alive` / `tombstoned` / `stale_version` / `not_found`. `EXECUTE` is granted to `ibex_evidence_relay` only (revoked from `PUBLIC` and `ibex_app`). Because a `SECURITY DEFINER` function runs with the owner's ACLs, the migration also adds a column-level `GRANT SELECT (id, org_id, deleted_at, evidence_fence_version) ON ibex_core.sessions TO ibex_service`; `BYPASSRLS` alone does not bypass table ACLs.

`services/relay/internal/fence` maps the outcome to the library's typed errors: `alive` → deliver, `tombstoned` / `stale_version` / `not_found` → `ErrTombstonedResource` (poison), and a non-`session` or malformed fence → `ErrUnsupportedFenceResource` (poison without retrying). Database or timeout errors stay retryable. The sink remains a mandatory `TombstoneFencedDeliverer`; legacy `Deliver` without a fence fails closed.

### 4. Observability and bounded labels

The daemon exposes `/health`, `/ready`, and `/metrics` using the shared health-check and metrics packages. Relay counters/histograms use bounded labels only: `ibex_relay_batches_total{result}`, `ibex_relay_claimed_total`, `ibex_relay_delivered_total`, `ibex_relay_retried_total`, `ibex_relay_dead_letter_total`, `ibex_relay_recovered_total`, `ibex_relay_cleanup_failures_total`, `ibex_relay_recover_errors_total`, `ibex_relay_cleanup_backlog_rows`, `ibex_relay_cleanup_backlog_refresh_errors_total`, `ibex_relay_batch_duration_seconds`, `ibex_relay_delivery_duration_seconds{result}`, `ibex_relay_fence_check_duration_seconds{outcome}`, and `ibex_process_up`. Logs carry IDs, counts, and reasons, never payload content.

## What this does not authorize

This record is deliberately narrow. It does **not**:

- accept a new contract shape or promote any G1–G7 registry entry;
- authorize a production or hosted ClickHouse sink, HA topology, backup/restore drill, or operator runbook evidence (GAP-011 stays open);
- add a tenant/agent allowlist, request-auth layer, or admin/operator endpoint to the relay;
- make chat acknowledgement response-bound, or make fence-check, outbox write, and projection a single atomic transaction (GAP-005 stays open);
- enable the daemon by default in any profile.

The ClickHouse sink adapter remains a non-production pilot gated at G4. Production enablement requires independent review, an accepted deployment profile, and the recovery/backup evidence GAP-011 tracks.

## Evidence

- `infra/migrations/postgres/000047_relay_fence_checker.{up,down}.sql` and `migrate_relay_fence_checker_integration_test.go` (definition/grants, fence outcomes, role isolation, clean rollback) pass against local PostgreSQL.
- `services/relay/internal/fence/session_fence_integration_test.go` and `services/relay/internal/bootstrap/relay_e2e_integration_test.go` exercise the pinned role, cross-tenant isolation, `PersistRun` → `ProcessBatch` delivery, tombstone → poison, and in-flight recovery on real PostgreSQL.
- Unit suites cover config bounds, fence mapping, loop/backoff, health/readiness, and shutdown ordering. Relay package coverage is recorded in the status ledger.
- All three `golangci-lint` configs and `go test -race -tags=integration -p 1 ./services/relay/...` pass locally.

These are local, disposable-PostgreSQL results. They are not hosted/HA, restore, or G4 sink evidence.

## Alternatives considered

- **Keep the library only.** Rejected: it leaves the fence race and retry/shutdown semantics unexercised and keeps the "default-disabled by absence of a daemon" statement true, which blocks any honest enforcement claim.
- **`SET ROLE` per transaction instead of a pinned startup option.** Rejected: `SET ROLE` on a pooled connection can leak role state across borrowers; pinning at connect time keeps every pool connection inside the relay role, including after reconnects. `ALTER ROLE <login> SET role = ...` remains a documented deployment alternative.
- **Read the session lifecycle row directly as the relay role.** Rejected: it would grant the relay direct table access and duplicate RLS/lifecycle logic; a `SECURITY DEFINER` helper keeps the ACL surface minimal and centralizes the version semantics.

## Review and expiry

Owner review is required before any status change or production enablement. Review/expiry is 2026-11-10, or earlier on a material authority, profile, or fence change.

## Addendum — allowlist and bounded tombstone compensation (2026-12-23)

The owner authorized a bounded follow-up to the local, default-off daemon. It supersedes only the allowlist sentence in "What this does not authorize"; the request-auth, atomicity, and status limitations there remain. It does not accept a new contract or promote any status; GAP-005 and GAP-011 remain open.

- **Tenant/agent allowlist.** Migration `000087_relay_outbox_allowlist` replaces the relay-callable outbox helpers with allowlist-filtered `SECURITY DEFINER` versions owned by `ibex_service`: claim, recover, mark-delivered, and mark-failure each take org and agent UUID text arrays. `ibex_evidence_relay` keeps no direct table access and receives `EXECUTE` only on the filtered functions (plus the existing session fence); the unfiltered and legacy paths are revoked. The relay requires `IBEX_RELAY_ALLOWED_ORG_IDS` and `IBEX_RELAY_ALLOWED_AGENT_IDS` when enabled (canonical UUID CSV, 1–256 distinct non-nil entries, both lists together, bounds validated while disabled too). A row is processable only when its org is allowed and an `evidence_runs` row in the same org binds the request to a non-null allowed agent that belongs to that org; a missing or mismatched binding fails closed and is never claimed, recovered, or marked.
- **Request-auth boundary.** No operator/control/admin HTTP API is added. `/health`, `/ready`, and `/metrics` remain the operational surface for the trusted network and must not be publicly exposed; there is still no separate request-auth credential, which remains an owner decision for GAP-011. The allowlist is supplied by the relay process: it is a least-privilege bound on a buggy daemon, not an authentication boundary against a compromised relay role or database credential, which can supply its own list. A row whose run binding or allowlist entry disappears after claim can remain `in_flight` until operator intervention; the binding deliberately ignores agent soft-deletion so evidence for a deleted agent can still drain instead of stranding.
- **Delete-vs-projection.** The ClickHouse pilot sink now rechecks the authoritative PostgreSQL fence after a projection write or dedupe hit. Only a terminal `ErrTombstonedResource` result (tombstoned, stale version, or not found) triggers an idempotent exact-key `ALTER TABLE … DELETE` compensation on `(org_id, event_id, aggregate_seq)`; transient or unsupported fence errors never compensate, and a failed compensation stays retryable instead of being dead-lettered. This narrows the race but is not atomic: a tombstone committed after the final recheck, a crash or ClickHouse outage between insert and compensation, and ClickHouse's asynchronous mutation can still leave a stale projection. A failed compensation keeps the outbox row retrying rather than poisoning it, so cleanup can continue until ClickHouse recovers and may retry indefinitely on a persistent failure. There is no cross-store transaction, no response-bound durable-before-ack, and no GAP-005 closure.
- **Evidence.** Local exact-tree PostgreSQL, ClickHouse, Go unit/race, migration, relay, repo-guard, documentation, and scanner results are recorded with the change; they are not hosted/HA, production-sink, restore, or independent-review evidence.

## Addendum — cleanup and recover observability (2026-12-29)

A bounded observability follow-up records two unlabeled relay counters without changing the contract, deployment posture, or security boundary; GAP-005 and GAP-011 remain open.

- **Persist-then-count cleanup state.** `RelayBatchResult.CleanupPending` counts only settled rows (a subset of `Failed`/`Poisoned`) after `mark_failure` commits while the durable `projection_cleanup_pending` flag remains true. Delivered, tombstone-cleared, mark-error, stale-ack, and canceled rows do not count; a non-tombstone permanent failure that preserves the flag does.
- **Unlabeled counters.** `ibex_relay_cleanup_failures_total` counts those settled failures; it repeats on each retry, is a subset of the retried/dead-lettered counts, and is not a backlog gauge. `ibex_relay_recover_errors_total` counts recover attempts that returned an error while the parent relay context was live (shutdown cancellation excluded; child operation timeout counts). Querying PostgreSQL `projection_cleanup_pending` rows shows the persisted-flag cleanup backlog rather than every obligation: a first failed or canceled settlement can return before `mark_failure` persists the flag (the row remains `in_flight` until stale recovery or retry), so an obligation can stay unflagged until a later settlement commits.
- **Evidence.** Local unit `go test -race -count=1 ./packages/evidenceoutbox/... ./packages/metrics/... ./services/relay/...` and integration `go test -tags=integration -race -count=1 -p 1 ./packages/evidenceoutbox/... ./services/relay/...` passed against local PostgreSQL 16 + ClickHouse (196 top-level tests, 340 including subtests; 0 skipped, 0 failed; evidenceoutbox 27.445s, clickhousesink 1.304s, bootstrap 43.917s, config 1.049s, fence 5.389s). Local only; not hosted/HA, production-sink, restore, or independent-review evidence.

## Addendum — persisted cleanup-backlog gauge (2026-12-29)

A bounded observability follow-up exposes the persisted cleanup backlog as a gauge without changing the contract, deployment posture, security boundary, or status; GAP-005 and GAP-011 remain open. It does not promote any status or acceptance.

- **Migrations.** `000090_relay_cleanup_backlog` adds the read-only, allowlist-scoped `SECURITY DEFINER` helper `ibex_core.evidence_outbox_count_cleanup_pending(TEXT[], TEXT[]) RETURNS BIGINT` (`STABLE`, owned by `ibex_service`, pinned `search_path`, `EXECUTE` granted only to `ibex_evidence_relay`). It counts `evidence_outbox` rows where `projection_cleanup_pending` is true, `org_id` is in the allowed orgs, and `evidence_outbox_row_allowed` passes the same run/agent binding as claim/recover/mark; it reuses the `000087` allowlist parser (invalid arrays/UUIDs fail `22023`) and adds no table access for the relay role. `000091_relay_cleanup_backlog_index` builds the single-statement concurrent partial index `idx_evidence_outbox_cleanup_pending` on `(org_id) WHERE projection_cleanup_pending`. `000092_relay_cleanup_backlog_index_valid` guards that index, refusing a non-index relation, an `INVALID`/not-ready index, or a valid wrong-shape index, with repair `DROP INDEX CONCURRENTLY ibex_core.idx_evidence_outbox_cleanup_pending`, `migrate force 90`, `migrate up`.
- **API.** `Relay.CleanupBacklog(ctx) (int64, error)` is a read-only single `SELECT` calling the `000090` helper with the relay's canonical org/agent allowlist arrays; it opens no transaction and wraps errors as `evidenceoutbox: cleanup backlog: %w`.
- **Loop refresh.** The daemon refreshes the gauge once per cycle, deferred after recover/batch, on its own bounded context derived from the parent (`min(OperationTimeout, 5s)`). It skips only on parent cancellation, not on cycle-budget expiry. A refresh failure while the parent is live logs a warning, increments `ibex_relay_cleanup_backlog_refresh_errors_total`, retains the last gauge value, and never alters the cycle result, backoff, or delivery; a successful refresh sets `ibex_relay_cleanup_backlog_rows` (registered at 0).
- **Scope limitations.** The gauge is persisted-flag only and not exhaustive: it excludes unflagged in-flight obligations (a first failed or canceled settlement can return before `mark_failure` persists the flag, leaving the row `in_flight` until stale recovery or retry) and flagged rows without a valid run/agent binding. It is per-process and must not be summed across replicas with overlapping allowlists. `ibex_relay_cleanup_failures_total` remains an event counter, not a backlog. Querying PostgreSQL directly remains a diagnostic.
- **No promotion.** No contract shape, status, security boundary, or GAP is promoted; GAP-005 and GAP-011 remain open, the daemon remains default-off and unenabled in any hosted/HA profile, and ClickHouse remains a G4-gated non-production pilot.
- **Evidence.** Added tests: `packages/evidenceoutbox/relay_cleanup_backlog_test.go`, `packages/metrics/registry_relay_test.go` updates, `services/relay/internal/bootstrap/loop_test.go` refresh tests, `services/relay/internal/bootstrap/relay_cleanup_backlog_integration_test.go` (3 real-PostgreSQL tests), `infra/migrations/postgres/migrate_relay_cleanup_backlog_integration_test.go`, and `infra/migrations/postgres/migrate_relay_cleanup_backlog_index_guard_integration_test.go`. Local observed results: unit `GOTOOLCHAIN=go1.26.12 go test -race -count=1 ./packages/evidenceoutbox/... ./packages/metrics/... ./services/relay/...` passed (evidenceoutbox 1.173s, clickhousesink 1.042s, metrics 5.103s, bootstrap 1.382s, config 1.051s, fence 1.042s); integration `go test -tags=integration -race -count=1 -p 1 ./packages/evidenceoutbox/... ./services/relay/...` passed against local PostgreSQL 16 + ClickHouse (evidenceoutbox 26.185s, clickhousesink 1.320s, bootstrap 51.427s, config 1.065s, fence 5.854s); targeted migrations `go test -tags=integration -count=1 -p 1 -run 'TestRelayCleanupBacklog|TestRelayOutboxAllowlist|TestRelayCleanupObligation|TestRetentionIndexGuard|TestOperatorReadIndexesExist' ./infra/migrations/postgres` passed (65.670s). Local disposable dependencies only; not hosted/HA, production-sink, restore, or independent-review evidence.

## Addendum — shared relay role/fence authority and proxy mapping proof (2026-12-29)

A bounded refactor moves the relay's role-pinning and session-fence authority out of the daemon so the proxy and relay share one implementation. It does not change the contract shape, deployment posture, security boundary, or status; GAP-005 and GAP-011 remain open, and the decisions and limitations in the sections above still apply.

- **Shared authority.** `RoleName`, `PinRole`, `AssertRole`, and `OpenDB` (pool limits 4/2) plus `SessionResourceType`, `NewSessionFenceChecker`, and `CheckFence` were moved verbatim from `services/relay/internal/bootstrap/wire.go` and `services/relay/internal/fence` into the shared `packages/evidenceoutbox/relayfence` package (`doc.go`, `README.md`, `role.go`, `session_fence.go`, with unit tests); the former daemon-local fence package under `services/relay` is deleted. Relay bootstrap wiring and the real-PostgreSQL fence integration test (`services/relay/internal/bootstrap/session_fence_integration_test.go`) use the shared package.
- **Proxy adoption.** Proxy session producer-redaction integration tests no longer carry hand-maintained local copies of role pinning or fence mapping. They open the pinned relay connection with `relayfence.OpenDB` and build `relayfence.NewSessionFenceChecker` with `metrics.NewRelay("proxy-session-e2e")`. `TestIntegration_ProducerRedactionE2ETombstonedSessionPoisonsWithoutProjection` proves a tombstoned session poisons through the production checker with zero ClickHouse projection. `fencedSinkDelivererE2E` remains a test-local interface-fit wrapper (not role/fence mapping authority); the production `metricsDeliverer` remains in `services/relay/internal/bootstrap`.
- **Proof boundary.** The proxy fixture exercises the production role pin and session fence checker alive and tombstone paths only. `stale_version`, `not_found`, unsupported, malformed, DB-error, and unknown-outcome fence mappings remain covered by `packages/evidenceoutbox/relayfence` unit tests and `services/relay/internal/bootstrap` real-PostgreSQL integration tests, not by the proxy fixture.
- **Evidence.** Local observed results: unit `go test -race ./packages/evidenceoutbox/... ./services/relay/... ./services/proxy/internal/http/session/...` passed; relay integration passed (evidenceoutbox 26.7s, bootstrap 60.1s, relayfence 1.05s); proxy session integration passed (full 4.192s with 4 `TestIntegration_ProducerRedaction` tests passing including the tombstone test; targeted 2.548s). Local only; not hosted/HA, production-sink, restore, or independent-review evidence.
