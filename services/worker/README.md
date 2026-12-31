# IBEX Worker service

Python Celery worker for async extraction, provider adapters, organization deletion, memory
erasure, capture-policy redaction/archive, billing reconciliation/rollups, and scheduled
maintenance sweeps. The `embedding` and `mcp_audit` queues are declared in the topology and
worker `-Q` commands but are reserved: no default worker task is registered on them. The current
implementation is mixed rather than a skeleton:

| Capability | Status | Evidence |
| --- | --- | --- |
| Session extraction and OpenAI/vLLM providers | **Shipped/verified by cassettes and unit tests** | `app/tasks/extraction.py`, `app/extraction/`, `eval/` |
| Memory writes from extraction | **Shipped** | `app/tasks/extraction.py`, memory client and contract tests |
| Organization deletion orchestration | **Shipped** | `app/tasks/org_deletion.py`, receipts/store modules |
| Per-memory erasure consumer (`ibex.worker.lifecycle.erase_memory`) | **Implemented; PostgreSQL and ClickHouse verified, object-store I/O stubbed in tests** | `app/tasks/lifecycle_erasure/`; `tests/integration/test_memory_lifecycle_erasure_postgres.py` (happy path) and `tests/integration/test_memory_lifecycle_erasure_retry_postgres.py` (failure, retry and isolation paths) run the real claim function and the real ClickHouse mutation, and replace object-store I/O because this suite has no MinIO |
| Billing reconciliation and budget rollups | **Shipped** | `app/tasks/billing_reconcile.py` and task routes |
| Dead-letter persistence, metrics, and OTel | **Shipped** | `app/observability.py`, failed-task repository, Prometheus rules |
| Scheduled maintenance sweeps (retention, billing reconciliation/rollups, lifecycle erasure) | **Shipped** | `app/tasks/maintenance.py`, `app/tasks/billing_reconcile.py`, `app/tasks/lifecycle_erasure/`, and beat entries in `app/celery_app.py` |

Queue names and beat registration do not imply that every task is production-ready; use the
capability table and the tests/source links above when enabling a task.

Handled per-memory erasure store failures retain a bounded exception type in receipt
errors (timeout and deadline branches keep their fixed sentinels). The store-stage and
object-store proof-check warnings retain IDs and the exception type, without exception
messages, traceback chains, or notes. Failure, retry, permanent-error, and
proof-invalidation decisions are unchanged. This bounded boundary does not close the
broader S14/C3c requirement or certify all worker diagnostics, and it does not rewrite
existing receipts. Regression coverage: `tests/unit/test_lifecycle_erasure_diagnostics.py`.

## Redis layout (shared instance)

| Logical role | DB index | Env knob |
| --- | --- | --- |
| Cache (proxy, memory, embedder) | 0 | `REDIS_DB_CACHE` |
| **Celery broker** | 1 | `REDIS_DB_QUEUE` |
| Rate limiting | 2 | `REDIS_DB_RATE_LIMIT` |
| **Celery results** | 3 | `REDIS_DB_RESULTS` |

Override broker-only with `IBEX_WORKER_BROKER_URL` or result-only with
`IBEX_WORKER_RESULT_BACKEND`. Set `IBEX_EXTRACTION_REDIS_URL` (or `REDIS_URL`) to change
the **shared base host** used to derive **both** broker and result-backend URLs
(unless overridden individually).

> **Note:** `TECH_STACK.md` shows broker `/0` and result `/1` — worker uses the
> `ENVIRONMENT_VARIABLES.md` DB allocation above to avoid cache key collisions.

## Queue topology

| Queue | Purpose | Priority |
| --- | --- | --- |
| `extraction` | Session → memory extraction | Cross-queue first; intra-queue Redis priority 0–9 |
| `embedding` | Reserved; no default worker task registered | After extraction |
| `maintenance` | Scheduled maintenance sweeps / housekeeping | After embedding |
| `mcp_audit` | Reserved; no default worker task registered | Lowest |

**Priority mechanism:** `x-max-priority` is RabbitMQ-only and **not** used. Cross-queue
order is worker `-Q extraction,embedding,maintenance,mcp_audit`. Intra-extraction priority
uses Celery Redis `broker_transport_options.priority_steps` (0–9).

## Run locally

```bash
# Infra
make compose-dev-up
make db-migrate

# Sync deps
cd services/worker && uv sync --extra dev

# Worker (all queues, left-to-right priority)
export POSTGRES_DSN='postgres://ibex:ibex@127.0.0.1:5432/ibex?sslmode=disable'
OTEL_EXPORTER_OTLP_ENDPOINT='http://127.0.0.1:4317' \
celery -A app.celery_app:celery_app worker \
  -Q extraction,embedding,maintenance,mcp_audit \
  --loglevel=info

# Beat (scheduled maintenance and billing sweeps)
celery -A app.celery_app:celery_app beat --loglevel=info

# Health ping
make worker-ping
```

Or use Makefile targets: `make worker-dev`, `make worker-beat-dev`, `make test-worker`.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `IBEX_WORKER_BROKER_URL` | derived | Full Celery broker URL (broker-only override) |
| `IBEX_WORKER_RESULT_BACKEND` | derived | Full result backend URL (result-only override) |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Shared base URL for derived broker/results |
| `REDIS_DB_QUEUE` | `1` | Broker logical DB |
| `REDIS_DB_RESULTS` | `3` | Result backend logical DB |
| `IBEX_WORKER_DATABASE_URL` / `POSTGRES_DSN` | (none) | Postgres DSN for dead-letter persistence and durable enqueue idempotency; required when enqueue HTTP is enabled |
| `IBEX_WORKER_METRICS_PORT` | `8006` | Prometheus `/metrics` HTTP port |
| `IBEX_WORKER_ENQUEUE_PORT` | `8007` | Starlette port for `POST /internal/extraction/enqueue` and `GET /health` ([ADR-0072](../../engineering/adr/0072-extraction-enqueue-via-worker-http.md)) |
| `IBEX_WORKER_ENQUEUE_HOST` | `127.0.0.1` | Bind host; compose sets `0.0.0.0` |
| `IBEX_WORKER_ENQUEUE_API_TOKEN` | (none) | Static Bearer for enqueue transport authentication only; **required to enable** enqueue HTTP (no non-empty default; missing/blank → server not started). Secret; never logged |
| `IBEX_WORKER_ENQUEUE_CLAIM_KEY` | (none) | HMAC key for `x-ibex-claim`; **required to enable** enqueue HTTP and must differ from the bearer (missing/blank/equal → server not started, `/ready` 503, claim verification 403 `claim_invalid`). One active key; rotation has no grace period. Secret; never logged |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | (none) | OTLP gRPC collector (optional) |
| `OTEL_SAMPLE_RATIO` | `0.01` | Trace sampling ratio |
| `IBEX_WORKER_MAINTENANCE_BEAT_SECONDS` | `300` | Beat interval for scheduled maintenance and billing sweeps |
| `IBEX_WORKER_FAILED_TASKS_SCRUB_DAYS` | `7` | Age at which `failed_tasks` payload columns are overwritten (P1-21) |
| `IBEX_WORKER_FAILED_TASKS_RETENTION_DAYS` | `30` | Age at which the `failed_tasks` row is deleted (P1-21) |
| `IBEX_WORKER_IDEMPOTENCY_LEDGER_RETENTION_HOURS` | `24` | Age after finalize at which a replay record is deleted (P2-12); live claims are never pruned |
| `IBEX_WORKER_USAGE_FACTS_RETENTION_MONTHS` | `13` | Whole months of `ibex.usage_facts` and `ibex.usage_fact_events` kept before each partition is dropped (P2-15, ADR-0101) |
| `IBEX_WORKER_RESULT_EXPIRES_SECONDS` | `3600` | Result TTL when `ignore_result=False` |
| `IBEX_WORKER_EXTRACTION_PROVIDER` | `openai` | `openai` or `vllm` |
| `OPENAI_API_KEY` | (none) | Required for `openai` |
| `IBEX_WORKER_EXTRACTION_BASE_URL` | (none) | Required for `vllm` |
| `IBEX_WORKER_MEMORY_BASE_URL` | (none) | Memory service origin |
| `IBEX_WORKER_MEMORY_API_TOKEN` | (none) | Bearer with `memory:write`; env mode only. Used only when `IBEX_WORKER_MEMORY_CREDENTIALS` is empty or absent (ignored, with a startup warning, when the map is non-empty). Refused in db mode |
| `IBEX_WORKER_MEMORY_CREDENTIALS` | (none) | Optional JSON list of exact per-org/per-agent memory tokens; a non-empty map is exact-key-only and a miss never falls back to the legacy token. Refused in db mode |
| `IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE` | `env` | `env` (map or legacy token) or `db` (sealed per-agent rows resolved through `ibex_core.lookup_agent_memory_credential` with the `ibex_worker` capability login; ADR-0108). Any other value fails startup |
| `IBEX_MEMORY_CREDENTIAL_KEY` | (none) | Base64-encoded 32-byte master key that unwraps sealed per-agent credentials. Required in db mode; secret, never logged |
| `IBEX_MEMORY_CREDENTIAL_KEY_ID` | `v1` | Key identifier matched against the sealed row's `key_id` (no key ring) |
| `IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS` | `250` | Per-lookup wall clock in milliseconds for the DB credential resolver (finite, `> 0`) |
| `IBEX_WORKER_SERVED_SCOPES` | (none) | Optional JSON list of exact served `(org_id, agent_id)` pairs; in env mode unset defaults to the credential-map keys (or unrestricted legacy mode when the map is empty); in db mode unset means unrestricted over active DB rows. An explicit list requires every configured map key to be inside it (a map key outside the scope or an explicit `[]` fails startup) and restricts a legacy token to its listed pairs. Out-of-scope tasks fail before the DB lookup, provider work, or HTTP with the same `MemoryCredentialUnavailable` as a missing credential |
| `CLICKHOUSE_DSN` | (none) | Empty skips `llm_traces` insert |

In `db` mode the worker resolves one token per extraction task before provider or engine work; it refuses
`IBEX_WORKER_MEMORY_CREDENTIALS` and `IBEX_WORKER_MEMORY_API_TOKEN` at startup, requires `POSTGRES_DSN` /
`IBEX_WORKER_DATABASE_URL`, and has no env/legacy fallback or cross-task token cache. Lookup failures collapse
to the same generic `MemoryCredentialUnavailable` error with no secret or connection detail. Database URL,
key, key id, and credential material are never echoed in startup or task errors.

Bootstrap-managed per-agent memory tokens (`memory-agent-service`) are minted with
`infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID`, reconciled from
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`, and sealed into `ibex_core.agent_memory_credentials` under
`IBEX_MEMORY_CREDENTIAL_KEY` (ADR-0108). In `db` mode (the v1 profile default) the worker
resolves the sealed `(org_id, agent_id)` row directly and needs no token map; the
`IBEX_WORKER_MEMORY_CREDENTIALS` map and `IBEX_WORKER_MEMORY_API_TOKEN` are legacy `env` mode only
and are refused in `db` mode. Archive/delete revokes immediately and the next bootstrap sweep
removes inactive agents; removing an entry for an active agent from `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`
does not revoke its row. Declare a subset with `IBEX_WORKER_SERVED_SCOPES` if the worker should
serve only those pairs.

Global default: `task_ignore_result=True` (fire-and-forget). Opt in per task for retry
visibility.

## Observability (m3.5.A.2)

- **OTel:** `IbexTask.__call__` wraps every task in a span (`ibex-worker` tracer). See [ADR-0062](../../engineering/adr/0062-worker-task-observability-dead-letter.md).
- **Dead-letter:** `task_failure` signal persists exhausted-retry failures to `ibex_core.failed_tasks` and increments `ibex_worker_task_dead_letter_total{task_name}`.
- **Metrics:** `GET :8006/metrics` when worker process is running (`ibex_process_up`, dead-letter counter).
- **Enqueue HTTP:** `POST :8007/internal/extraction/enqueue` (static Bearer plus a signed `x-ibex-claim` and required `Idempotency-Key`, max 256 characters) admits `extract_session_memories` through the tenant-scoped PostgreSQL `ibex_core.idempotency_ledger` before Celery `apply_async`. The claim is HMAC-SHA256 signed with `IBEX_WORKER_ENQUEUE_CLAIM_KEY`, which must be distinct from the `IBEX_WORKER_ENQUEUE_API_TOKEN` bearer; a missing, blank, or bearer-equal key fails closed (server does not start, `/ready` 503, claim verification 403 `claim_invalid`). A missing `x-ibex-claim` header returns 403 `claim_required`; malformed claims, wrong MACs, bearer-signed or old-key claims, and claims verified under missing/blank/bearer-equal claim-key configuration return 403 `claim_invalid` (an expired claim returns 403 `claim_expired`). Rotation has no grace period: proxy and worker must switch to the same single active claim key together, and old-key claims are rejected. The full normalized payload (org, agent, session, and every turn) is hashed; replay returns the original task ID, changed payloads return 409, active claims return 409 with `Retry-After`, and dispatch failures release the claim. A claim whose org/agent/session disagrees with the body returns 403 `claim_scope_mismatch`. If dispatch succeeds but `ledger.finalize` does not commit, the handler returns 503 and the claim may remain active for its 120-second lease. Same-key retries during that lease return 409 `idempotency_in_progress`; after expiry, a retry may reclaim the claim and dispatch the task again. If finalization committed but its response was lost, a retry replays the stored result instead. PostgreSQL configuration is required for this mutation surface; without it, the endpoint fails closed with 503. `GET :8007/ready` checks the enqueue token, distinct claim key, PostgreSQL ledger, and Redis broker; it returns 503 when any dependency is unavailable. `GET :8007/health` stays **unauthenticated** (liveness only; no secrets), matching embedder `/health`. Without `IBEX_WORKER_ENQUEUE_API_TOKEN` and a valid distinct `IBEX_WORKER_ENQUEUE_CLAIM_KEY`, the enqueue server does not start.
- **Alert:** `IBEXWorkerTaskDeadLettered` in `infra/monitoring/prometheus/rules/ibex-worker.yml`.

### Local verification

```bash
make compose-test-up           # test stack: PostgreSQL 5433, Redis 6380 (runner migrates it)

# Local opt-in: clear inherited Redis/Postgres overrides; the runner fails closed on non-test endpoints.
env -u REDIS_URL -u IBEX_EXTRACTION_REDIS_URL -u IBEX_WORKER_REDIS_URL \
  -u IBEX_WORKER_BROKER_URL -u IBEX_WORKER_RESULT_BACKEND \
  -u REDIS_DB_QUEUE -u REDIS_DB_RESULTS \
  -u IBEX_WORKER_REDIS_DB_QUEUE -u IBEX_WORKER_REDIS_DB_RESULTS \
  -u IBEX_TEST_REDIS_PORT \
  -u POSTGRES_TEST_DSN -u POSTGRES_MIGRATE_DSN -u IBEX_TEST_POSTGRES_PORT \
  IBEX_WORKER_INTEGRATION_TESTS=1 make test-worker-integration
```

The dead-letter integration tests in `tests/integration/test_dead_letter_integration.py` use the
test-only probe from `tests/integration/task_probes.py` to exercise the full retry → dead-letter
path and assert the persisted `ibex_core.failed_tasks` row and Prometheus counters in-process.
No failure-probe task is registered in production.

## Architecture seams

- `IbexTask` base class holds retry policy; **no** `on_failure` override (signals in `app/observability.py`).
- `app/task_lifecycle.py` — structured start/complete logging via `task_prerun` / `task_postrun`.
- `app/observability.py` — OTel spans, Prometheus metrics, dead-letter handler.
- `app/retention.py` — the `retention_sweep` windows (P1-21 / P2-12 / P2-15). Postgres work goes
  through three `SECURITY DEFINER` functions owned by `ibex_service` (migration `000076`): the
  `ibex_worker` login holds no grant on `ibex_core.failed_tasks` or `ibex_core.idempotency_ledger`,
  so the sweep issues no row-level DML and names no org. Only `state='finalized'` ledger rows are
  removed; a live claim is never pruned.
  The two backends are gated independently: with `CLICKHOUSE_DSN` set and no PostgreSQL DSN the
  partition window still runs, and the task result names each backend it skipped in `skipped`.
  Cross-tenant reach is recorded in two places: the ClickHouse partition drop (a partition covers
  every tenant) and the three Postgres definer bodies (retention is store-wide, `failed_tasks.org_id`
  is nullable, and no tenant identity holds `EXECUTE`). Both are the recorded exceptions to
  "filter `org_id` explicitly"; a tenant cannot call the Postgres functions, and an integration test
  asserts that.
- `app/extraction/memory_writer.py` — memory HTTP 409 handler dual-reads the canonical `error`
  envelope first and falls back to the legacy top-level `detail` shape. Deploy this dual reader to
  workers before upgrading the memory service; during the transition memory 409 responses keep the
  legacy `detail` mirror alongside `error`.

## Tests

`make test-worker` runs unit tests. `make test-worker-integration` runs against the dedicated
test stack (`make compose-test-up`: PostgreSQL `5433`, Redis fixed at `6380`). Local runs require
explicit opt-in and should clear inherited dev/prod Redis and Postgres overrides:

```bash
env -u REDIS_URL -u IBEX_EXTRACTION_REDIS_URL -u IBEX_WORKER_REDIS_URL \
  -u IBEX_WORKER_BROKER_URL -u IBEX_WORKER_RESULT_BACKEND \
  -u REDIS_DB_QUEUE -u REDIS_DB_RESULTS \
  -u IBEX_WORKER_REDIS_DB_QUEUE -u IBEX_WORKER_REDIS_DB_RESULTS \
  -u IBEX_TEST_REDIS_PORT \
  -u POSTGRES_TEST_DSN -u POSTGRES_MIGRATE_DSN -u IBEX_TEST_POSTGRES_PORT \
  IBEX_WORKER_INTEGRATION_TESTS=1 make test-worker-integration
```

CI uses `CI=true`; the runner never defaults `IBEX_WORKER_INTEGRATION_TESTS` itself. Before
migrations or tests it uses the canonical dedicated test Redis base
`redis://127.0.0.1:6380/0` when `REDIS_URL` is unset, and fails closed when `REDIS_URL`,
`IBEX_EXTRACTION_REDIS_URL`, or `IBEX_WORKER_REDIS_URL` is set to anything else, including empty.
When set, `IBEX_WORKER_BROKER_URL` and `IBEX_WORKER_RESULT_BACKEND` must equal the matching
dedicated test queue/results URLs (`redis://127.0.0.1:6380/1` and `/3` by default); queue/results
DB overrides and their `IBEX_WORKER_*` aliases must be non-empty, distinct non-zero indices in
`1..15` matching the selected values. Set-but-empty Redis variables are rejected. Integration
fixtures re-check the resolved endpoints regardless of opt-in. The dedicated test Redis port is
fixed at `6380` in both local runs and CI (CI maps its Redis service to `6380`); any other
`IBEX_TEST_REDIS_PORT` value, including empty, is rejected fail-closed.

Integration tests that `TRUNCATE ibex_core.failed_tasks` use `POSTGRES_TEST_DSN` when supplied.
Otherwise the runner derives `postgres://ibex:ibex@127.0.0.1:5433/ibex_test`. Explicit
`POSTGRES_TEST_DSN`, `POSTGRES_MIGRATE_DSN`, and `IBEX_TEST_POSTGRES_PORT` overrides remain
available only when intentionally targeting a dedicated test database; CI can continue to override
these values explicitly.

## Manual vLLM verification (not CI)

CI has **no GPU runner**. The self-hosted path (`IBEX_WORKER_EXTRACTION_PROVIDER=vllm`) is
covered in unit tests with `httpx.MockTransport` only. Live verification against a real
vLLM process is **manual** — do not treat the mocked unit tests as satisfying a live
integration signal.

### Stand up Qwen2.5-14B-Instruct

```bash
# Example: OpenAI-compatible vLLM server (adjust GPU flags / model to your hardware)
docker run --gpus all -p 8000:8000 vllm/vllm-openai:latest \
  --model Qwen/Qwen2.5-14B-Instruct \
  --served-model-name Qwen2.5-14B-Instruct

# If 14B VRAM does not fit, substitute Qwen2.5-7B-Instruct and set:
# IBEX_WORKER_EXTRACTION_VLLM_MODEL=Qwen2.5-7B-Instruct
# with --served-model-name Qwen2.5-7B-Instruct (must match the env value)
```

### Point the worker at vLLM

```bash
export IBEX_WORKER_EXTRACTION_PROVIDER=vllm
export IBEX_WORKER_EXTRACTION_BASE_URL=http://127.0.0.1:8000/v1
export IBEX_WORKER_MEMORY_BASE_URL=http://127.0.0.1:8005
export IBEX_WORKER_MEMORY_API_TOKEN='…'  # memory:write PAT; never commit
# Optional: CLICKHOUSE_DSN for llm_traces; empty skips insert fail-open
```

Enqueue `ibex.worker.extraction.extract_session_memories` with a completed-session payload
(`org_id`, `agent_id`, `session_id`, `turns` list).

### What confirms correctness

1. Worker task returns `status=ok` (or `skipped` only for intentional session gates).
2. Model content is JSON matching `BatchExtractionResult`:
   `{"turns":[{"turn_index":0,"memories":[…]}]}` with **no** markdown fences.
3. Memory service receives one POST per extracted memory with matching `session_id` /
   labels / optional temporal fields.
4. If `CLICKHOUSE_DSN` is set, `ibex.llm_traces` gains a row with `provider=vllm`,
   token counts, and **no** prompt/completion text.

This path is **not run in CI**. A GPU-backed integration job remains an explicit follow-up
when a GPU runner exists — do not silently check that box.

## Extraction quality eval (m3.5.B.4 / ADR-0066)

Gold-set harness under `eval/` (cassette CI for OpenAI; vLLM manual side-by-side).
Contract hashes (`prompt_sha256` / `schema_sha256`), `cassette_kind`, and the oracle +
prompt/schema PR gate: see [`eval/gold_set/v1/README.md`](eval/gold_set/v1/README.md) and
`eval/check_oracle_cassette_policy.py`.

```bash
cd services/worker
.venv/bin/pytest -q eval/
.venv/bin/python eval/run_eval.py --mode cassette
.venv/bin/python eval/regression_gate.py   # exit 1 on >3pp CI regression
```

- Gold set docs: [`eval/gold_set/v1/README.md`](eval/gold_set/v1/README.md)
- Workflow: `.github/workflows/extraction-eval.yml` (smoke/fast/full)
- Site: `/benchmarks/extraction-quality`
- Manual vLLM metrics: run `--mode vllm` after the section above, then update
  `baseline_results.json` `providers.vllm` (`enforcement` stays `manual`)
