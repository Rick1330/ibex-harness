# Relay service

Deployable evidence relay daemon for the `ibex_core.evidence_outbox` outbox. It claims
pending rows, verifies an authoritative tombstone/version fence, delivers to a
projection sink, and finalizes the row. It is **default-off** and is not certified
for hosted or HA use.

- Status: `implemented-local` (issue [#1002](https://github.com/Rick1330/ibex-harness/issues/1002)); GAP-011 remains open.
- Decision record: [ADR-0085](../../engineering/adr/0085-evidence-relay-daemon-and-session-fence.md).

## Source entry points

| Path | Responsibility |
| --- | --- |
| `cmd/relay/main.go` | Process entrypoint (`os.Exit(bootstrap.Run(os.Args[1:]))`). |
| `internal/bootstrap/run.go` | Gate check, runtime construction, loop + HTTP lifecycle. |
| `internal/bootstrap/wire.go` | Role-pinned PostgreSQL pool, ClickHouse pilot sink, fence checker, relay wiring. |
| `internal/bootstrap/loop.go` | Claim/deliver cycle, backoff, stale in-flight recovery. |
| `internal/bootstrap/health.go` | `/health`, `/ready`, `/metrics`. |
| `internal/bootstrap/shutdown.go` | Drain ordering, dependency close. |
| `internal/config/` | Env var parsing, defaults, bounds, fail-closed validation. |
| `packages/evidenceoutbox/relayfence/` | Shared role-pinning (`RoleName`, `PinRole`, `AssertRole`, `OpenDB`) and authoritative session fence checker over migration `000047`; used by relay bootstrap and proxy integration fixtures. |

The relay library itself lives in `packages/evidenceoutbox` (`relay.go`); this service
is the process wrapper, a consumer of the shared `packages/evidenceoutbox/relayfence`
role/fence authority, and the operational surface.

## Behavior

- When `IBEX_RELAY_ENABLED=false` (default) the daemon logs a reason and exits `0` without connecting to anything. Configuration is still validated first, so a missing or invalid `IBEX_ENV` fails closed (exit `1`) before the disabled fast path.
- When enabled it requires both `IBEX_RELAY_POSTGRES_DSN` and `IBEX_RELAY_CLICKHOUSE_DSN`; a missing or unreachable dependency is a fatal startup error (exit `1`).
- Each cycle recovers stale in-flight rows, claims a batch, and for each row: validates redaction class/fence/digest, checks the authoritative session fence, delivers through the fence-aware sink hook, then marks delivered or (on failure) failed/poison.
- Claim, recovery, and mark helpers are allowlist-filtered: a row is processed only when its org is allowed **and** its `evidence_runs` row binds the same org/request to an allowed, non-null agent that belongs to that org. Rows with no matching run/agent are never claimed, recovered, or marked.
- The ClickHouse sink rechecks the authoritative fence after a projection write (or dedupe hit). A terminal tombstone/stale/not-found result triggers an idempotent exact-key `ALTER TABLE … DELETE` compensation and is never acknowledged as success; a compensation failure stays retryable. This narrows the race but is not a cross-store transaction.
- A cleanup obligation is carried by the durable `evidence_outbox.projection_cleanup_pending` boolean from migration `000089`, not inferred from `last_error` text. A cleanup-pending failure sets the flag (`ErrProjectionCleanupPending`); `mark_delivered` clears it. A retryable failure on a flagged row stays `failed` even at or above `IBEX_RELAY_MAX_ATTEMPTS`, and a permanent failure still poisons immediately: a tombstone/stale decision clears the flag because compensation completed, while other permanent failures preserve it so the obligation remains visible.
- Fence `alive` delivers; `tombstoned`, `stale_version`, or `not_found` poisons the row (`ErrTombstonedResource`); a non-`session`/malformed fence poisons without retry (`ErrUnsupportedFenceResource`); database errors stay retryable.
- `ProcessBatch` isolates each claimed row: a per-row delivery, acknowledgement, or mark-failure error is recorded and the remaining claimed rows are still processed. A cancelled context stops the remaining rows without marking them failed. The batch returns the joined errors, and its counters include only settled rows.
- Shutdown sets draining, cancels the loop, waits for the in-flight batch, then closes the HTTP surface and dependencies. Claims abandoned by an interrupted batch are recovered by the next cycle's stale-recovery window (`IBEX_RELAY_RECOVER_AFTER`) rather than released at shutdown, which would also reset other instances' claims.

## Configuration

| Variable | Default | Bounds | Notes |
| --- | --- | --- | --- |
| `IBEX_RELAY_ENABLED` | `false` | `1/true/yes/on` or `0/false/no/off` | Gate; enabling requires both DSNs. |
| `IBEX_RELAY_POSTGRES_DSN` | — | — | Secret. Pool is role-pinned at connect time. |
| `IBEX_RELAY_CLICKHOUSE_DSN` | — | — | Secret. Projection pilot sink. |
| `IBEX_RELAY_ALLOWED_ORG_IDS` | Required when enabled | Canonical UUID CSV, 1–256 | Tenant allowlist. Validated even while disabled; both allowlists must be set together. |
| `IBEX_RELAY_ALLOWED_AGENT_IDS` | Required when enabled | Canonical UUID CSV, 1–256 | Agent allowlist. A claimed row must bind to an evidence run in the same org with an allowed, non-null agent. |
| `IBEX_RELAY_POLL_INTERVAL` | `2s` | `500ms`–`5m` | Idle poll interval. |
| `IBEX_RELAY_BATCH_SIZE` | `32` | `1`–`256` | Rows claimed per cycle. |
| `IBEX_RELAY_MAX_ATTEMPTS` | `8` | `1`–`100` | Attempts before a row is poisoned. |
| `IBEX_RELAY_RECOVER_AFTER` | `60s` | `1s`–`1h` | Stale in-flight recovery age. |
| `IBEX_RELAY_OPERATION_TIMEOUT` | `30s` | `1s`–`5m` | Per-cycle dependency deadline. |
| `IBEX_RELAY_ERROR_BACKOFF` | `5s` | `500ms`–`1m` | Error backoff base (doubles, capped at `1m`). |
| `IBEX_SHUTDOWN_TIMEOUT` | `30s` | — | Shared graceful-shutdown budget. |
| `IBEX_ENV`, `IBEX_SERVICE_NAME`, `IBEX_LOG_LEVEL`, `IBEX_PORT` | — | — | Shared process settings; `IBEX_ENV` is required. |

Secrets are never logged, and error messages do not echo DSNs.

## Identity and prerequisites

The daemon connects as a login role and pins `ibex_evidence_relay` per connection via the
PostgreSQL startup option `-c role=ibex_evidence_relay` (URL and keyword DSN forms are
supported). It asserts `current_user = ibex_evidence_relay` at startup and fails closed
otherwise. Deployment must grant membership of `ibex_evidence_relay` to that login role;
`ibex_evidence_relay` stays `NOLOGIN` and is not granted to `ibex_app`. Migration `000047`
grants it `EXECUTE` on the session fence helper; migration `000087` grants it `EXECUTE` on the
allowlist-filtered outbox helpers and revokes the unfiltered/legacy ones. Migration `000089`
replaces the filtered helpers with cleanup-flag-aware versions (17-column claim, 8-argument
`mark_failure` requiring a non-null boolean), preserving `ibex_service` ownership,
`SECURITY DEFINER`, pinned `search_path`, and the same least-privilege grants. Migration
`000090` adds the allowlist-scoped read-only count helper
`ibex_core.evidence_outbox_count_cleanup_pending(TEXT[], TEXT[])` (STABLE `SECURITY DEFINER`,
owner `ibex_service`, pinned `search_path`, relay-only `EXECUTE`), reusing the `000087` allowlist
parser (invalid arrays/UUIDs fail `22023`); `000091` builds the partial index
`idx_evidence_outbox_cleanup_pending` on `ibex_core.evidence_outbox (org_id) WHERE
projection_cleanup_pending` concurrently; `000092` guards that index (refuses a non-index, an
`INVALID`/not-ready index, or a valid wrong-shape index). It still has no direct table access.

## Metrics

`ibex_relay_batches_total{result}`, `ibex_relay_claimed_total`, `ibex_relay_delivered_total`,
`ibex_relay_retried_total`, `ibex_relay_dead_letter_total`, `ibex_relay_recovered_total`,
`ibex_relay_cleanup_failures_total`, `ibex_relay_recover_errors_total`,
`ibex_relay_cleanup_backlog_rows`, `ibex_relay_cleanup_backlog_refresh_errors_total`,
`ibex_relay_batch_duration_seconds`, `ibex_relay_delivery_duration_seconds{result}`,
`ibex_relay_fence_check_duration_seconds{outcome}`, and `ibex_process_up`. Labels are
bounded; unknown values collapse to `error`.

`ibex_relay_cleanup_failures_total` is unlabeled and counts settled failure rows after a
committed `mark_failure` whose durable `projection_cleanup_pending` flag remains true. It is
a subset of the retried/dead-lettered counts, repeats each time a flagged row fails again on
retry, and is an event counter, not a current backlog gauge. `ibex_relay_recover_errors_total`
is unlabeled and counts recover attempts that returned an error while the parent relay
context was live: a shutdown cancellation is excluded, while a child operation timeout under
a live parent counts.

`ibex_relay_cleanup_backlog_rows` is an unlabeled gauge of outbox rows in this process's
allowlist whose durable `projection_cleanup_pending` flag is still set at the last successful
refresh, computed by `Relay.CleanupBacklog` through the `000090` helper; it is registered at
`0`. The loop refreshes it once per cycle after recover/batch on its own bounded context
(`min(OperationTimeout, 5s)` derived from the parent); it skips only on parent cancellation,
not on cycle-budget expiry. A refresh failure while the parent is live logs a warning,
increments `ibex_relay_cleanup_backlog_refresh_errors_total` (unlabeled), retains the last
gauge value, and never alters the cycle result, backoff, or delivery; a successful refresh
sets the gauge.

## Testing

```sh
# Unit (relay library, shared role/fence authority, + daemon)
GOTOOLCHAIN=go1.26.12 go test -race -count=1 ./packages/evidenceoutbox/... ./packages/evidenceoutbox/relayfence/... ./services/relay/...

# Integration (requires PostgreSQL and ClickHouse; use -p 1 so migration locks do not collide)
POSTGRES_TEST_DSN=postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable \
  GOTOOLCHAIN=go1.26.12 go test -tags=integration -race -count=1 -p 1 ./packages/evidenceoutbox/... ./packages/evidenceoutbox/relayfence/... ./services/relay/...

# Proxy session producer-redaction relay integration (uses the production relayfence checker)
POSTGRES_TEST_DSN=postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable \
  GOTOOLCHAIN=go1.26.12 go test -tags=integration -race -count=1 -p 1 ./services/proxy/internal/http/session/...

# Relay migrations, including 000089 apply/rollback/round-trip and 000090-000092
POSTGRES_TEST_DSN=postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable \
  GOTOOLCHAIN=go1.26.12 go test -tags=integration -p 1 ./infra/migrations/postgres \
  -run 'TestRelayOutboxAllowlist|TestRelayCleanupObligation|TestRelayCleanupBacklog'
```

CI wiring: `go-services` (unit + build), `relay-integration` (PostgreSQL integration),
plus the shared race, lint, coverage, govulncheck, and license jobs.

## Known limitations

- ClickHouse remains a non-production projection pilot (G4-gated); there is no production sink or hosted/HA recovery evidence.
- `ibex_relay_cleanup_backlog_rows` is a persisted-flag gauge, not an exhaustive backlog count. It counts only rows whose durable `projection_cleanup_pending` flag is set and that pass the allowlist and run/agent binding predicate, so it excludes unflagged in-flight obligations — a first failed or canceled settlement can return before `mark_failure` persists the flag (the row remains `in_flight` until stale recovery or retry), so an obligation can stay unflagged until a later settlement commits — and excludes flagged rows without a valid run/agent binding. It is per-process and must **not** be summed across replicas with overlapping allowlists. A failed refresh retains the last successful value; `ibex_relay_cleanup_backlog_refresh_errors_total` surfaces refresh failures. `ibex_relay_cleanup_failures_total` remains an event counter that repeats on retry, not a backlog. Querying PostgreSQL `projection_cleanup_pending` rows directly remains a diagnostic, not a replacement for the gauge or a total-obligation count.
- No request-auth credential or operator/admin endpoint exists. `/health`, `/ready`, and `/metrics` are operational endpoints for the trusted network and must not be publicly exposed; this absence of a separate request-auth layer is a GAP-011 owner-decision residual.
- The allowlist is supplied by the relay process: it bounds a buggy daemon, but it is not an authentication boundary against a compromised relay role or database credential, which can supply its own list.
- A row whose run binding or allowlist entry disappears after claim can remain `in_flight` until operator intervention. The binding ignores agent soft-deletion so evidence for a deleted agent can still drain rather than strand.
- The fence read, outbox write, projection, and post-write compensation are not a single atomic transaction. Compensation is best effort: a concurrent tombstone after the final recheck, a crash or ClickHouse outage between insert and compensation, and ClickHouse's asynchronous mutation can still leave a stale projection. A failed compensation keeps the outbox row retrying instead of poisoning it, so cleanup can run until ClickHouse recovers; it can therefore retry indefinitely on a persistent failure.
- Chat acknowledgement is not response-bound, so durable-before-ack is not yet proven end to end.
- Rollout ordering: `000087` sorts after `000084_retention_sweep_legal_hold` and the `000085`/`000086` idempotency retention migrations already on main, and requires `000082_service_credentials`; `000089` sorts after `000088` and requires `000087`. Never apply either ahead of its predecessors, because golang-migrate records a higher version and skips lower ones on future `migrate up` runs.
- Stop or disable the relay while `000087` applies. The migration revokes the pre-`000087` relay-callable helpers, so an old binary fails with `42883` until it is upgraded; a database rollback restores those helpers for the old binary, and binaries must not be mixed across that rollback.
- Stop or disable the relay while `000089` applies, then start the new binary. Rollback stops the relay, applies `000089` down (which restores the `000087` helper signatures and appends the cleanup marker to `last_error` for flagged rows), then starts the previous binary. Never run old and new binaries mixed across apply or rollback.
- `000090`/`000091`/`000092` sort after `000089` and require `000087` and `000089`. They are additive: `000090` adds the count helper, `000091` creates the partial index concurrently as a single statement, and `000092` guards its shape and validity. Apply them while the relay is stopped or disabled, then start the new binary. Rollback stops the relay and applies `000092` down (a no-op), `000091` down (drops the index concurrently), then `000090` down (drops the helper), then starts the previous binary; never mix binaries across apply or rollback. An `INVALID` index left by an interrupted concurrent build is refused by `000092`; repair with `DROP INDEX CONCURRENTLY ibex_core.idx_evidence_outbox_cleanup_pending`, `migrate force 90`, then `migrate up`.
- GAP-005 and GAP-011 remain open; see the [gap register](../../engineering/architecture-v2/18-gap-register.md).
