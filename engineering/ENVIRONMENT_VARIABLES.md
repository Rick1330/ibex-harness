# IBEX Harness — Environment Variables Registry

## 1) Purpose

This document is the **single source of truth** for:

- every environment variable used by IBEX Harness,
- which services use it,
- whether it is required vs optional,
- default values and safe development defaults,
- and security/rotation requirements.

**Current state:** Phases **0–2.5** are shipped; Phase **3** memory substrate is in progress. Variables marked **shipped** are wired today.
Variables marked **planned (2.5+)**, **planned (3+)**, etc. are the redesigned-roadmap planning
baseline — exact names may change during implementation when live code and an ADR say so. Keep this
file aligned with [`services/README.md`](../services/README.md),
[`packages/README.md`](../packages/README.md), and [`engineering/roadmap-archive/legacy-roadmap/`](roadmap-archive/legacy-roadmap/).

**Rule:** If a service reads an environment variable, it must be documented here.  
**Rule:** If a variable is documented here, it must be referenced exactly (same name, same meaning) in code (once that surface ships).  
**Rule:** Do not invent production secrets in examples; use placeholders.

---

## 2) Conventions

### 2.1 Naming

- All variables are uppercase, underscore-separated.
- Prefer consistent prefixes:
  - `IBEX_...` for project-wide concerns
  - `POSTGRES_...`, `REDIS_...`, `CLICKHOUSE_...`, `S3_...` for infra
  - `JWT_...`, `OIDC_...` for auth
  - `OTEL_...` for OpenTelemetry
  - `SENTRY_...` for error tracking

### 2.2 Do not leak secrets

Secrets must never be:

- committed to git
- printed to stdout
- logged
- embedded in client bundles (dashboard)

### 2.3 Loading and precedence

Host-run Go and Python services read the process environment; they do not automatically load a `.env` file from a
service directory. Nuxt is the one exception: `services/console` loads its own `.env` during `nuxt dev` and
`nuxt build`, so an existing file there can set `NUXT_PUBLIC_IBEX_ENV`; the built Console server reads the process
environment. For every other service, export values in the shell or inject them through the process manager. The root
Make targets are a separate Compose convenience: they pass `infra/compose/<kind>/.env.example` explicitly with
`docker compose --env-file`. Compose also reads a project `.env` for interpolation by default, so pass `--env-file`
explicitly when you need to know which file supplied a value.

Where a service supports CLI flags, the effective order is:

1. CLI flags
2. Process environment
3. Documented defaults (safe defaults only)

### 2.4 “Required” means required

If a variable is marked **Required** for a service, the service must:

- fail fast at startup if missing
- print a safe error message (no secrets in logs)

---

## 3) Environment Profiles

### 3.1 Local development

- Use Docker Compose to run infra dependencies; Make targets select the tracked `.env.example` with an explicit `--env-file`.
- Run host services with exported process environment variables; copying a per-service `.env.example` does not load it.
  The Console is the exception: `nuxt dev` in `services/console` loads that directory's `.env`.
- Use “mock mode” for Chat Completions if you do not want to set live provider keys. Mock mode does not satisfy the
  Responses route, which requires a registered Responses-capable provider and a verified capability manifest.

### 3.2 Staging

- Mirrors production topology but smaller
- Uses real TLS, real auth flows, real telemetry
- Uses controlled LLM keys (or mock mode depending on policy)

### 3.3 Production

- Uses managed secrets (Vault/Secrets Manager)
- Enforces strict security gates (mTLS optional, but recommended)
- Tight quotas and alerting enabled

---

## 4) Global Variables (All Services)

These apply across services, or are read by most services.

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `IBEX_ENV` | Yes | Service-specific; Proxy, Auth, and Context have no process-startup default | `development` \| `staging` \| `production` | Proxy, Auth, and Context must explicitly set this value; an unset/empty or unknown value is rejected so a deployment cannot silently become development, serve plaintext gRPC, or inherit the development-only unsigned context compatibility path |
| `IBEX_SERVICE_NAME` | Yes | (none) | Name of service (e.g., `proxy`, `auth`, `memory`) | Used for logs/metrics; not secret |
| `IBEX_LOG_LEVEL` | No | `INFO` | `DEBUG` \| `INFO` \| `WARN` \| `ERROR` | `DEBUG` may expose sensitive details; never enable in prod broadly |
| `IBEX_LOG_FORMAT` | No | `json` | `json` only in production | Human-readable may be okay locally |
| `IBEX_PORT` | Yes | service-specific | Service listen port | Not secret |
| `IBEX_PUBLIC_BASE_URL` | No | (none) | Public URL for links in emails/webhooks | Ensure correct in prod |
| `IBEX_ALLOWED_ORIGINS` | No | `http://localhost:3100` | CORS allow-list for operator UI origins (comma-separated). Used by **`services/api`** (4.P.0). Never `*`. | Must be exact origins in prod; see [ADR-0078](adr/0078-operator-runtime-topology.md) |
| `IBEX_SHUTDOWN_TIMEOUT` | No | `30s` (Go) / `30` (API) | Graceful drain on SIGTERM. Go services: duration string. **`services/api`**: integer seconds (also accepts `30s`). | SIGINT immediate in Go; API drains operator SSE within this budget ([ADR-0018](adr/0018-graceful-shutdown.md), [ADR-0078](adr/0078-operator-runtime-topology.md)) |
| `IBEX_OPERATOR_FEATURE_ENABLED` | No | `false` | Kill switch for operator session/SSE routes on `services/api` (default off until 4.P.1) | Set `true` only for local smoke / after RS256 readiness |
| `IBEX_OPERATOR_ALLOW_RAW_READ` | No | `false` | Per-action kill switch for operator raw-read | Default deny |
| `IBEX_OPERATOR_ALLOW_EXPORT` | No | `false` | Per-action kill switch for operator export | Default deny |
| `IBEX_OPERATOR_ALLOW_DELETE` | No | `false` | Per-action kill switch for operator delete | Default deny |
| `IBEX_OPERATOR_ALLOW_REPLAY` | No | `false` | Per-action kill switch for operator replay | Default deny |
| `IBEX_OPERATOR_ALLOW_SECRET_USE` | No | `false` | Per-action kill switch for secret-use | Default deny |
| `IBEX_AUTH_TOTP_ENABLED` | No | `false` | Auth: enable TOTP enroll/confirm/step-up RPCs | Default off |
| `IBEX_SSE_WRITE_DEADLINE_SECONDS` | No | `15` | Finite operator-event SSE write deadline (stricter than provider SSE) | F4-033 |
| `IBEX_OPERATOR_EVENTS_CHANNEL` | No | `ibex:operator:events` | Redis pub/sub channel for operator-event fan-in | Not a secret |

### Tracing/Correlation

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_REQUEST_ID_HEADER` | No | `X-Request-ID` | Header name for request IDs |
| `IBEX_TRACE_ID_HEADER` | No | `X-Trace-ID` | Header name for trace IDs |

---

## 5) Database (PostgreSQL) Variables

Go Auth and Proxy use `POSTGRES_DSN` for their PostgreSQL connections. The Python Management API uses
`IBEX_API_DATABASE_URL` with the `postgresql+asyncpg://` scheme; it is documented in the Management API table in §10.
The Worker has separate aliases documented in §13. Do not use the Python API variable or driver scheme for Go services.

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `POSTGRES_DSN` | Auth: Yes; Proxy: conditional | (none) | Go PostgreSQL DSN, e.g. `postgres://user:pass@host:5432/db?sslmode=disable` | Secret (contains password) |
| `POSTGRES_MIGRATE_DSN` | No | (derived) | Go migrate runner DSN (`postgres://...` for lib/pq). If unset, `POSTGRES_DSN` is normalized (driver suffix stripped, `sslmode=disable` added when missing). | Secret |
| `POSTGRES_TEST_DSN` | No | `postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable` | Integration tests (compose test stack on port 5433) | Secret |
| `IBEX_USE_TESTCONTAINERS` | No | unset | Set to `1` to start Postgres/Redis via testcontainers instead of compose | Non-secret |
| `POSTGRES_HOST` | Optional* | `localhost` | Host if DSN not used | Prefer DSN |
| `POSTGRES_PORT` | Optional* | `5432` | Port | |
| `POSTGRES_DB` | Optional* | `ibex` | Database name | |
| `POSTGRES_USER` | Optional* | `ibex` | Username | Secret-ish |
| `POSTGRES_PASSWORD` | Optional* | (none) | Password | Secret |
| `IBEX_RUNTIME_DB_PASSWORD` | v1-single-node profile: Yes | (none) | Password for the `ibex_runtime` capability login; the one-shot `migrate provision` writes its SCRAM verifier | **Secret.** Generated by `make v1-secrets`; must differ from `POSTGRES_PASSWORD` and from the other capability passwords |
| `IBEX_AUTH_DB_PASSWORD` | v1-single-node profile: Yes | (none) | Password for the `ibex_auth` capability login; the one-shot `migrate provision` writes its SCRAM verifier | **Secret.** Same generator and distinctness rule as above |
| `IBEX_WORKER_DB_PASSWORD` | v1-single-node profile: Yes | (none) | Password for the `ibex_worker` capability login; the one-shot `migrate provision` writes its SCRAM verifier | **Secret.** Same generator and distinctness rule as above |
| `IBEX_BOOTSTRAP_DB_PASSWORD` | v1-single-node profile: Yes | (none) | Password for the `ibex_bootstrap` capability login; the one-shot `migrate provision` writes its SCRAM verifier | **Secret.** Same generator and distinctness rule as above |
| `IBEX_CONTEXT_DB_PASSWORD` | v1-single-node profile: Yes | (none) | Password for the `ibex_context` capability login (credential lookup only, ADR-0108); the one-shot `migrate provision` writes its SCRAM verifier | **Secret.** Same generator and distinctness rule as above |
| `POSTGRES_POOL_SIZE` | No | `10` | Pool size per instance | Tune per service |
| `POSTGRES_MAX_OVERFLOW` | No | `10` | Pool overflow | Prevent stampedes |
| `POSTGRES_POOL_TIMEOUT_SECONDS` | No | `10` | Acquire timeout | Avoid hung requests |
| `POSTGRES_STATEMENT_TIMEOUT_MS` | No | `5000` | DB statement timeout | Critical for reliability |
| `POSTGRES_APPLICATION_NAME` | No | `ibex-{service}` | Name shown in pg_stat_activity | Useful for ops |

\*If DSN is present, host/port/db/user/password should be ignored.

### Capability-login passwords (v1-single-node profile)

The profile's migrations create five capability logins — `ibex_runtime`, `ibex_auth`, `ibex_worker`,
`ibex_bootstrap` and `ibex_context` — inert, with no password and `CONNECTION LIMIT 0`. The five `IBEX_*_DB_PASSWORD`
variables above give each one a pre-computed SCRAM-SHA-256 verifier in a single transaction; `migrate provision` is their only writer, and
`make v1-secrets` (`infra/scripts/gen-v1-secrets.sh`) is their only generator. The plaintext lives only in
`infra/compose/v1-single-node/.env` (mode `0600`) and is read only by the one-shot `provision` service. Provision refuses
to commit when a value is missing, is not printable ASCII without spaces, is not pairwise distinct, or equals
`POSTGRES_PASSWORD`, because credential reuse would silently collapse two roles into one. No other process derives or
defaults them, so an empty entry fails the profile instead of starting with an unset password.

They are documented here because the profile reads them, and because every application service now authenticates with one. The profile's seven application DSNs name the capability logins directly — bootstrap `ibex_bootstrap` (`POSTGRES_DSN`), auth `ibex_auth` (`POSTGRES_DSN`), proxy `ibex_runtime` (`POSTGRES_DSN`), api `ibex_runtime` (`IBEX_API_DATABASE_URL`), memory `ibex_runtime` (`IBEX_MEMORY_DATABASE_URL`), worker `ibex_worker` (`POSTGRES_DSN`), context `ibex_context` (`IBEX_CONTEXT_DATABASE_URL`, credential lookup only, ADR-0108) — while `migrate` and `provision` (`POSTGRES_MIGRATE_DSN`) stay on the owner login, because provision alters each capability role's password and migrations create cluster-global roles. Each
long-running service asserts the login at startup and refuses to run on the owner or a superuser: proxy
(`services/proxy/internal/bootstrap/postgres.go`:280-306), auth (`services/auth/cmd/auth/login.go`:57-84), api
(`services/api/app/db.py`:46-80), memory (`services/memory/app/capability_login.py`:41-72), worker
(`services/worker/app/db.py`:112-148), and context's DB credential store (`ibex_context` asserted at pool start).
`ibex_context` has no table grants; its only read path is `EXECUTE` on
`ibex_core.lookup_agent_memory_credential` (migration `000103`). A login that cannot
authenticate fails the start rather than degrading; a grant a service lacks surfaces on the first read as an error,
never as a silent read on the owner. `make repo-guards` runs
`infra/scripts/check-tenant-pin.py`, which fails a tracked Go function that reads an `ibex_core` tenant table or writes
`app.current_org_id` without also pinning a tenant role (both `SET LOCAL ROLE ibex_app` and the
`set_config('app.current_org_id', ...)` GUC in the same function, or a pin wrapper: `pgtenant.PinOrg`, `setOrgRLS`, or
`setOrgScope`), and a tracked Python file that writes `app.current_org_id` without a role pin. The check is same-file and
syntactic, and it is neither order- nor path-sensitive, so a pass is not proof of isolation.

### RLS Context Settings (service internal behavior)

These are not env vars, but mandatory behavior:

- Every request must set:
  - `SET LOCAL app.current_org_id = '{org_id}'`
  - `SET LOCAL app.current_user_id = '{user_id}'` (if available)
  - `SET LOCAL app.is_service_account = 'true'` or `'false'` (string; migrations compare to `'true'`)

---

## 6) Redis Variables

**Phase 1 implemented:** `services/proxy` only (org-level rate limiting + `/ready` health check).

**Phase 2+ (documented for future services):** api, memory, context, worker.

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `REDIS_URL` | Proxy required outside development; service-specific elsewhere | (empty in development) | e.g. `redis://:password@host:6379/0` | Secret if password present; proxy configuration rejects absence outside development; Redis operation failures return 503 before provider work |
| `REDIS_DB_CACHE` | No | `0` | DB index for caches | Keep consistent |
| `REDIS_DB_QUEUE` | No | `1` | DB index for queues/streams (Celery broker lists) | Keep consistent |
| `REDIS_DB_RATE_LIMIT` | No | `2` | DB index for rate limiting | Optional separation |
| `REDIS_DB_RESULTS` | No | `3` | DB index for Celery result backend keys | Short TTL; separate from broker |
| `REDIS_CONNECT_TIMEOUT_MS` | No | `200` | Connection timeout | Critical path needs low |
| `REDIS_READ_TIMEOUT_MS` | No | `200` | Read timeout | Critical path needs low |
| `REDIS_WRITE_TIMEOUT_MS` | No | `200` | Write timeout | |
| `REDIS_MAX_RETRIES` | No | `2` | Retries on transient errors | Keep small (latency) |
| `REDIS_TLS_ENABLED` | No | `false` | Enable TLS for Redis | Required in some envs |

---

## 7) ClickHouse Variables

Used by: **proxy (trace writes), api (analytics), worker (billing/analytics), dashboard (server-only analytics)**

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `CLICKHOUSE_DSN` | Conditional | (none) | HTTP app DSN, e.g. `http://user:pass@host:8123/db`; optional for Chat Completions trace writes, required for the Responses usage writer | Secret if password present |
| `CLICKHOUSE_MIGRATE_DSN` | No | native `localhost:9002` | golang-migrate native TCP DSN; HTTP `8123` is remapped to `9002` when used as fallback | Prefer explicit migrate DSN |
| `CLICKHOUSE_DATABASE` | No | `ibex` | DB name | |
| `CLICKHOUSE_HTTP_PORT` | No | `8123` | HTTP API port | |
| `CLICKHOUSE_NATIVE_PORT` | No | `9000` | Native protocol port (compose host map often `9002`) | |
| `CLICKHOUSE_INSERT_BATCH_SIZE` | No | `500` | Batch size for inserts | Trade latency vs throughput |
| `CLICKHOUSE_INSERT_FLUSH_MS` | No | `200` | Flush interval | Ensure bounded buffering |
| `CLICKHOUSE_QUERY_TIMEOUT_MS` | No | `5000` | Query timeout | Prevent stuck analytics |
| `CLICKHOUSE_ORG_FILTER_ENFORCEMENT` | No | `true` | Reject queries without org filter | Must remain true in prod |

**Important:** ClickHouse has no RLS. Code must enforce org filters. Schema: Phase 2 `ibex.llm_traces` ([ADR-0033](adr/0033-clickhouse-schema.md)); apply with `make clickhouse-migrate`.

---

## 8) Object Storage (S3/MinIO) Variables

Used by: **api, worker, dashboard (exports), session replay subsystems**

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `S3_ENDPOINT` | Yes | (none) | e.g. `http://localhost:9100` for dev MinIO | Use HTTPS in prod |
| `S3_REGION` | No | `us-east-1` | Region (AWS compatibility) | |
| `S3_ACCESS_KEY` | Yes | (none) | Access key | Secret |
| `S3_SECRET_KEY` | Yes | (none) | Secret key | Secret |
| `S3_BUCKET_SESSIONS` | No | `ibex-sessions` | Bucket for session archives | |
| `S3_BUCKET_EXPORTS` | No | `ibex-exports` | Bucket for exports | |
| `S3_BUCKET_BACKUPS` | No | `ibex-backups` | Bucket for backups | Secret-ish |
| `S3_USE_PATH_STYLE` | No | `true` (MinIO) | Path-style access | Needed for MinIO |
| `S3_TLS_VERIFY` | No | `true` | Verify TLS certificates | Should be true in prod |

---

## 9) Proxy Service Variables (Phase 1)

Used by: **proxy** (`services/proxy`)

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `IBEX_ENV` | Yes | (none; required explicitly) | Proxy runtime profile: `development`, `staging`, or `production` | Missing/empty is rejected; do not rely on an implicit development profile in deployment |
| `REDIS_URL` | Required outside development | (empty in development) | Proxy Redis for shared rate limiting, token-revocation SUBSCRIBE (`ibex:token:revocations`), model-policy invalidation SUBSCRIBE (`model_policy_updates:*`), and `/ready`. Development may use a Noop limiter when unset and start serving local requests, but Redis remains a critical readiness check, so `/ready` intentionally stays degraded until Redis is available. Outside development the Proxy rejects unset Redis. When configured Redis is unavailable, rate-limited work fails closed with 503. Auth-cache wrapping is skipped when Redis is absent/unhealthy so token revocations use direct gRPC validation; model-policy cache may rely on its bounded TTL when invalidations cannot be delivered. | Secret if password present |
| `IBEX_PORT` | No | `8080` | HTTP listen port | |
| `IBEX_AUTH_GRPC_ADDR` | No | `127.0.0.1:9091` | Auth gRPC target for ValidateToken | Internal; TLS 1.2+ outside development (ADR-0097 §4) |
| `IBEX_AUTH_GRPC_CA_FILE` | Outside development | (empty) | PEM CA bundle used to verify the AuthService gRPC certificate | Required outside development: the proxy dials TLS 1.2+ with only that CA and fails startup if it is missing. Development may omit it for the plaintext local AuthService |
| `IBEX_SHUTDOWN_TIMEOUT` | No | `30s` | Graceful shutdown drain | |
| `IBEX_RATE_LIMIT_DEFAULT_RPM` | No | `60` | Default org RPM (also default agent RPM when no per-agent DB override) | |
| `IBEX_RATE_LIMIT_GLOBAL_RPM` | No | `100000` | Shared RPM ceiling across all proxy instances using the same Redis namespace/deployment | |
| `IBEX_RATE_LIMIT_ORG_OVERRIDES` | No | (empty) | `uuid=rpm` pairs (env seed; DB overrides from m4.B.2 win when present) | |
| `IBEX_REQUEST_ID_HEADER` | No | `X-Request-ID` | Inbound request ID header | |
| `IBEX_TRACE_ID_HEADER` | No | `X-Trace-ID` | Trace ID response header | |
| `IBEX_AUTH_VALIDATE_TIMEOUT` | No | `50ms` (code); `2s` in `services/proxy/.env.example` for local dev | Per-request auth validate budget (`ValidateToken` / `ValidateAgent`); also bounds `IssuePolicySnapshot` (GAP-002) | Code default per [ADR-0011](../engineering/adr/0011-proxy-auth-client.md); use `2s` locally when Argon2 verify exceeds 50ms — see [TROUBLESHOOTING.md](TROUBLESHOOTING.md) §3.3 |
| `IBEX_PROXY_POLICY_PUBLIC_KEYS` | Staging/production yes (when protected routes mounted, GAP-002); optional in development | (empty; stage disabled) | JSON object mapping policy-signing key ids to PEM RSA public keys from AuthService (`IBEX_AUTH_POLICY_SIGNING_KEY_PEM`); verified before mutating chat/responses/session-terminate and auth-probe requests. The same generated key set (`policy_public_keys.json`) is independently consumed by context assembly as `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE`; no second keyset is generated | Public keys only; staging/production construction fails closed without fetcher+verifier. The proxy retains and forwards the exact verified envelope in `AssembleContextRequest.policy_snapshot` (field 14, ADR-0102) and a protected-profile context server verifies it again. See [Errors](/docs/api-reference/errors) `SNAPSHOT_*` |
| `IBEX_PROXY_POLICY_PUBLIC_KEYS_FILE` | No | (empty) | Path to the JSON policy key set, used when `IBEX_PROXY_POLICY_PUBLIC_KEYS` is empty | Inline JSON wins; a set-but-unreadable or invalid file fails startup. Exists because Compose `.env` cannot carry multi-line PEM JSON. The v1 profile mounts the same generated `policy_public_keys.json` into context as `IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE` |
| `IBEX_PROXY_POLICY_MIN_EPOCH` | No | `0` (accept any) | Minimum accepted signing-key epoch; snapshots below fail closed with `SNAPSHOT_EXPIRED` | Raise during key rotation; pair with the auth `IBEX_AUTH_POLICY_EPOCH` and the context `IBEX_CONTEXT_POLICY_MIN_EPOCH` (>= 1 in protected profiles) |
| `IBEX_PROXY_POLICY_REVOKED_KEY_IDS` | No | (empty) | Comma-separated policy-signing key ids explicitly rejected even if still present in `IBEX_PROXY_POLICY_PUBLIC_KEYS`/`_FILE`; entries are trimmed, empty fields ignored, duplicates removed; requires policy keys configured (a non-empty list without keys fails startup). Context independently reads its own list as `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS` | Read at proxy startup from the process environment; changing it requires recreating the proxy container with the new environment (for example `make v1-down && make v1-up` or `compose up -d --force-recreate`), because `docker compose restart` reuses the existing container environment. Context revocation is separate and requires recreating the context container too; no live key-revocation propagation is claimed. Rejected envelopes map to `403 SNAPSHOT_KEY_UNKNOWN` (same external code as an unknown key) |
| `IBEX_PROXY_DEPRECATIONS_FILE` | No | (empty selects `engineering/architecture-v2/contracts/deprecations.json`, resolved upward from the working directory) | Committed deprecation record the proxy reads at startup. Only `surface: "proxy"` entries participate: each names one exact request `path` — a template, a trailing slash, a query, or whitespace is a startup error — and that path is the selector for which requests receive the headers. `buildDeprecationNotices` keeps an entry only when it is `announced` and has `headers_implemented: true`; the emitting middleware then sets `Deprecation` and `Sunset` only while the sunset date has not passed | A missing file means "no deprecated routes" and announces nothing. An unreadable file, invalid JSON, a foreign schema, or an entry the emitter cannot honour faithfully is a **startup error**, not a silent skip. Read-only path; never request input |
| `IBEX_BUDGET_RESERVATION_LEASE` | No | `15m` | Lease TTL for hard-cap budget admission holds (`budget-reservation.v1`, GAP-006); an expired lease is reclaimable by the worker sweep after its grace window | Validated `1m`–`24h`; must cover the longest stream/retry window before a hold is reclaimed |
| `IBEX_AUTH_CACHE_ENABLED` | No | `true` | Request bloom + LRU wrap for ValidateToken ([ADR-0028](adr/0028-auth-cache-design.md)). Wrap is **skipped** (WARN) when `REDIS_URL` is empty or Redis Ping fails — revoke must not rely on LRU TTL alone without the pub/sub channel ([ADR-0029](adr/0029-token-revocation-propagation.md)). | Set `false` to force every request through gRPC |
| `IBEX_AUTH_CACHE_LRU_CAPACITY` | No | `5000` | Max claims entries per proxy process | |
| `IBEX_AUTH_CACHE_LRU_MAX_TTL` | No | `30s` | Max cache TTL (also max revoke lag if a pub/sub message is missed) | Requires Redis + healthy Ping for cache wrap |
| `IBEX_AUTH_CACHE_BLOOM_EXPECTED_ITEMS` | No | `10000` | Bloom sizing for invalid token hashes | |
| `IBEX_AUTH_CACHE_BLOOM_FP_RATE` | No | `0.001` | Target false-positive rate (0.1%) | |
| `IBEX_MAX_REQUEST_BODY_BYTES` | No | `1048576` | Max chat request body (1 MiB) | See [ADR-0013](../engineering/adr/0013-proxy-input-validation-and-error-envelope.md) |
| `POSTGRES_DSN` | Conditional | (empty) | Postgres for directive reads and session store. When set, enables chat hot-path session lifecycle (GetOrCreate + async checkpoints). Empty → session features disabled; with Redis enables cached directive resolver | Secret; must match migrated schema |
| `IBEX_DIRECTIVE_CACHE_TTL` | No | `60s` | Redis TTL for `{org_id}:directive:{agent_id}` cache entries | Requires `POSTGRES_DSN` + `REDIS_URL` |
| `IBEX_SESSION_CACHE_TTL` | No | `60s` | Redis TTL for `session:{org_id}:{agent_id}:{external_id}` hot-path cache | Requires `REDIS_URL`; fail-open to Postgres |
| `IBEX_SESSION_CHECKPOINT_WORKERS` | No | `8` | Async checkpoint worker count (non-dropping pool) | |
| `IBEX_SESSION_CHECKPOINT_QUEUE` | No | `256` | Buffered checkpoint queue depth; full queue blocks submitter after response flush | |
| `IBEX_SESSION_GETORCREATE_TIMEOUT` | No | `50ms` | Hot-path GetOrCreate deadline; timeout fails open (omit session header, skip checkpoint) | |
| `IBEX_SESSION_IDLE_TIMEOUT` | No | `45m` | Mark `active` sessions `abandoned` when `updated_at` is older than this | Requires `POSTGRES_DSN`; proxy ticker |
| `IBEX_SESSION_SWEEP_INTERVAL` | No | `1m` | How often the idle sweeper runs; must be ≤ idle timeout | Multi-replica safe via advisory lock |
| `IBEX_EXTRACTION_TURNS_TTL` | No (**3.5.D.4**) | same as idle timeout | Redis TTL for `{org_id}:session:{agent}:{external_id}:extraction_turns` on shared `REDIS_URL` (proxy has no separate extraction Redis) | Fail-open on chat path; ADR-0072 |
| `IBEX_WORKER_ENQUEUE_BASE_URL` | No (**3.5.D.4**) | (empty) | Worker enqueue HTTP origin (e.g. `http://worker:8007`) | Empty disables proxy enqueue client |
| `IBEX_WORKER_ENQUEUE_API_TOKEN` | Conditional (**3.5.D.4**) | (empty) | Shared bearer for proxy→worker `POST /internal/extraction/enqueue` transport authentication only; the signed claim in `x-ibex-claim` names the tenant authority | Required with base URL; no non-empty default; empty token disables enqueue. Secret; never logged |
| `IBEX_WORKER_ENQUEUE_CLAIM_KEY` | Conditional (**3.5.D.4**) | (empty) | Shared HMAC-SHA256 key the proxy signs the `x-ibex-claim` tenant claim with; distinct from the bearer `IBEX_WORKER_ENQUEUE_API_TOKEN` | Required when `IBEX_WORKER_ENQUEUE_BASE_URL` and `IBEX_WORKER_ENQUEUE_API_TOKEN` are set; missing/blank/equal-to-bearer fails config validation at startup when enqueue is configured, and the client never signs or sends without a distinct claim key. One active key; rotation has no grace period. Secret; never logged |
| `IBEX_IDEMPOTENCY_TTL` | No | `24h` | Redis TTL for completed `idempotency:{org_id}:{key}` chat Idempotency-Key records ([ADR-0035](adr/0035-chat-idempotency-key.md)). Pending claims use a separate ~9m package default. | Requires `REDIS_URL`; empty Redis → Noop (no dedupe) |
| `IBEX_IDEMPOTENCY_REDIS_TIMEOUT` | No | `50ms` | Per claim/commit Redis budget; timeout fail-opens without dedupe | Aligns with auth validate budget class |
| `IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE` | No | `2m` | Durable PostgreSQL idempotency claim lease for proxy chat and session termination; owned claims heartbeat at `max(1s, lease/3)` (ADR-0104) | Must be at least 3s; validation fails at startup otherwise |
| `IBEX_ERROR_DOCS_BASE` | No | (empty) | Base URL for `docs_url` in error envelope | Omit in dev when unset |
| `IBEX_LLM_MODE` | No | `mock` | `mock` \| `live` — `mock` registers an in-process Chat Completions stub; `live` registers OpenAI, Anthropic, and/or self-hosted when configured ([ADR-0026](adr/0026-openai-client-design.md), [ADR-0040](adr/0040-anthropic-provider-adapter.md), [ADR-0042](adr/0042-self-hosted-openai-compatible-adapter.md)). Only `mock` is rejected when `IBEX_ENV=production`; `live` is accepted in every profile and needs at least one configured provider | Default `mock` for CI/dev Chat Completions without API key; `/v1/responses` additionally requires a Responses-capable provider, verified manifest, credentials, and usage writer |
| `OPENAI_API_KEY` | Live (≥1 of OpenAI/Anthropic/self-hosted) | (none) | OpenAI API key (or OpenAI-compatible provider key) | Secret; never logged |
| `OPENAI_BASE_URL` | No | `https://api.openai.com/v1` | OpenAI API base URL | Use `https://openrouter.ai/api/v1` for OpenRouter; do **not** point this at self-hosted vLLM ([ADR-0042](adr/0042-self-hosted-openai-compatible-adapter.md)) |
| `IBEX_LLM_EXTRA_MODELS` | No | (none) | Comma-separated extra live-mode model IDs beyond the default OpenAI allowlist | e.g. `openai/gpt-oss-20b:free` for OpenRouter; each ID needs an `IBEX_MODEL_CAPABILITY_OVERLAYS` entry |
| `OPENAI_REQUEST_TIMEOUT` | No | `120s` | Upstream request timeout | Also used as the self-hosted HTTP timeout |
| `OPENAI_MAX_RETRIES` | No | `3` | Retries on 429/5xx/network | Shared retry budget for self-hosted chat calls |
| `OPENAI_RETRY_BASE_DELAY` | No | `500ms` | Exponential backoff base | |
| `ANTHROPIC_API_KEY` | Live (≥1 of OpenAI/Anthropic/self-hosted) | (none) | Anthropic API key for Messages API adapter ([ADR-0040](adr/0040-anthropic-provider-adapter.md)) | Secret; never logged |
| `ANTHROPIC_BASE_URL` | No | `https://api.anthropic.com` | Anthropic API base URL | Override for gateways/proxies |
| `ANTHROPIC_REQUEST_TIMEOUT` | No | `120s` | Anthropic non-stream HTTP timeout | Stream bounded via request context |
| `ANTHROPIC_MAX_RETRIES` | No | `3` | Anthropic-specific retries (**includes HTTP 529** overloaded) | Do not copy OpenAI retry list verbatim |
| `ANTHROPIC_RETRY_BASE_DELAY` | No | `500ms` | Anthropic exponential backoff base | Cap 30s + jitter |
| `ANTHROPIC_EXTRA_MODELS` | No | (none) | Comma-separated extra Claude model IDs beyond the built-in allowlist | Each ID needs an `IBEX_MODEL_CAPABILITY_OVERLAYS` entry |
| `IBEX_MODEL_CAPABILITY_OVERLAYS` | Conditional | (none) | JSON array of capability rows for ExtraModels / self-hosted models ([ADR-0041](adr/0041-model-capability-registry.md)) | Required when ExtraModels or `IBEX_SELFHOSTED_MODELS` is set; fail-closed at registry build |
| `IBEX_SELFHOSTED_ENABLED` | No | `false` | Register OpenAI-compatible self-hosted backend ([ADR-0042](adr/0042-self-hosted-openai-compatible-adapter.md)) | Air-gapped / vLLM / TGI / Ollama path |
| `IBEX_SELFHOSTED_BASE_URL` | Conditional | (none) | Base URL ending in `/v1` for self-hosted OpenAI-compatible API | Required when enabled; private/loopback allowed only when enabled |
| `IBEX_SELFHOSTED_MODELS` | Conditional | (none) | Comma-separated model IDs served by that backend | Overlay `provider` must be `openai` (wire dialect) |
| `IBEX_SELFHOSTED_API_KEY` | No | (none) | Optional bearer for self-hosted servers that require one | Secret if set; Authorization omitted when empty |
| `IBEX_SELFHOSTED_READY_TIMEOUT` | No | `60s` | Bootstrap `GET /models` probe deadline | Fail-closed at boot |
| `IBEX_SELFHOSTED_READY_POLL` | No | `2s` | Bootstrap probe interval | |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_FAILURES` | No | `5` | Consecutive Complete failures before self-hosted breaker opens | |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_COOLDOWN_SECONDS` | No | `30` | Breaker cool-down / Retry-After in seconds (all providers) | Integer seconds (not Go duration string) |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_WINDOW_SECONDS` | No | `30` | Rolling window for hosted OpenAI + Anthropic breakers | Integer seconds |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_BUCKET_PERIOD_SECONDS` | No | `3` | Rolling-window bucket width | Integer seconds; must be ≤ window |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_MIN_SAMPLES` | No | `10` | Minimum samples before rolling trip | |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_FAILURE_RATE` | No | `0.5` | Rolling failure-rate threshold | Float in (0, 1] |
| `IBEX_PROVIDER_FALLBACK_MAX_DEPTH` | No (**4.C.4**) | `1` | Max hops from org `fallback_chain` after primary Complete failure | Values `<1` clamp to `1`; empty chain = opt-out |
| `IBEX_CONTEXT_ENABLED` | No (**3.5.D.2**) | `false` | Master switch for context-assembly injection on chat completions; `false` = Phase 2 directive-only (no Assemble gRPC). Independent of empty `IBEX_CONTEXT_GRPC_TARGET` (nil client) | Additive; fail-open. With a non-empty target, validate rejects `IBEX_CONTEXT_ENABLED=true` outside `IBEX_ENV=development` unless `IBEX_CONTEXT_COLOCATED=true` ([ADR-0097](adr/0097-v1-supported-profile.md) §4) |
| `IBEX_CONTEXT_COLOCATED` | No (**ADR-0097 §4**) | `false` | Declares that the context process shares the proxy's network namespace and binds a loopback IP literal, permitting the plaintext context hop outside development | Fail-closed opt-in. It never relaxes the loopback-target rule: a non-loopback target is still rejected before the opt-in is considered |
| `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` | Conditional (**ADR-0096**) | (empty) | Shared caller token sent as exactly one `x-ibex-context-service-token` gRPC metadata entry on every context RPC; required when `IBEX_CONTEXT_ENABLED=true` and `IBEX_CONTEXT_GRPC_TARGET` is set | Secret; never logged. Must be distinct from both auth-service credentials (`IBEX_AUTH_LIFECYCLE_TOKEN` and `IBEX_AUTH_ISSUE_TOKEN`, which travel as `x-ibex-service-token`) and from every memory credential configured for context (`IBEX_CONTEXT_MEMORY_API_TOKEN` and any token in `IBEX_CONTEXT_MEMORY_CREDENTIALS`). Proxy startup also fails when the context server rejects this token, and the target must be a loopback IP literal |
| `IBEX_CONTEXT_GRPC_TARGET` | No (**3.5.D.1**) | `127.0.0.1:9092` | Proxy dial target for ContextAssemblyService (distinct from server bind `IBEX_CONTEXT_GRPC_ADDR`) | Empty skips dial (nil client); host:port when set. When context is enabled the host must be a loopback IP literal (`127.0.0.1` or `::1`); hostnames are rejected because the dial re-resolves them and the token is cleartext |
| `IBEX_CONTEXT_ASSEMBLE_TIMEOUT` | No (**3.5.D.1**) | `45ms` | Per-call AssembleContext budget on the proxy client | Independent of server `IBEX_CONTEXT_TIMEOUT` / `IBEX_CONTEXT_DEADLINE_MS` |
| `IBEX_CONTEXT_TIMEOUT` | No (**3.5.C.2**) | `45ms` | Outer parallel-retrieval deadline for context library (`ContextSettings.timeout_ms`); accepts `45` or `45ms` | Fail-open on timeout — return partial sources |
| `IBEX_CONTEXT_PACKER_DP_CELL_CEILING` | No (**3.5.C.4**) | `437570` (`70×6251`) | If `n × (buckets+1)` exceeds this, `ContextPacker` falls back to greedy ([ADR-0069](../engineering/adr/0069-context-packer-dp-knapsack.md)) | Safety valve for pathological DP table sizes |
| `IBEX_CONTEXT_PACKER_MAX_CONSECUTIVE_SKIPS` | No (**3.5.C.4**) | `5` | Greedy fallback consecutive-skip limit before stopping | Used only on greedy path |
| `IBEX_CONTEXT_FORMATTER_NONCE_BYTES` | No (**3.5.C.5**) | `16` | Byte length for `secrets.token_urlsafe` **per-assembly** nonce on `<ibex_memory>` delimiters (range 1..64; [ADR-0070](../engineering/adr/0070-context-formatter-ordering-nonce.md)) | One nonce per `ContextFormatter.format()` call; not a secret to log |
| `IBEX_CONTEXT_EMBED_METADATA` | No (**3.5.D.3**) | `false` | Embed top-level `ibex` JSON in non-streaming chat responses via `IBEXMetadataStage` | Off by default; no-op per request when Assemble was not attempted |
| `IBEX_EXTRACTION_REDIS_URL` | No (**3.5.D.4** / worker) | falls back to `REDIS_URL` | Worker-only alias for shared Redis base (Celery broker + results). **Proxy does not read this** — turn-buffer uses `REDIS_URL` | Secret if password present; see §11 Worker |
| `IBEX_TOKENIZER_MODE` | No | `local` | `local` \| `service` \| `dual` — how proxy counts tokens | **Shipped 2.5.G2.M1:** `local` only; `service`/`dual` rejected at validate |
| `IBEX_TOKENIZER_ASSET_DIR` | No | (bundled) | Optional BPE override dir (`o200k_base.tiktoken`, etc.) | Air-gapped friendly; defaults to embedded assets |
| `IBEX_TOKENIZER_SERVICE_URL` | Planned **2.5+** | (none) | Python tokenizer-service base URL | Deferred until service mode lands |
| `IBEX_DEFAULT_PROVIDER` | Planned **4** | `openai` | Org-level default when multi-provider routing is live | Phase 2/2.5 use registry registration |

**Context caller authentication (ADR-0096).** The context hop is authenticated with a shared service token, and its preconditions are enforced at proxy startup:

- `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` is required when `IBEX_CONTEXT_ENABLED=true` and `IBEX_CONTEXT_GRPC_TARGET` is set. The value is secret, is never logged, and must be at least 32 characters of `[A-Za-z0-9_-]`. **Operator obligation:** use a distinct value from `IBEX_AUTH_LIFECYCLE_TOKEN` and `IBEX_AUTH_ISSUE_TOKEN` (and from `IBEX_CONTEXT_MEMORY_API_TOKEN` and every token in `IBEX_CONTEXT_MEMORY_CREDENTIALS`, which the context server enforces at startup). The proxy does not hold any auth-service or memory credential, so it cannot compare against them; reusing one value would let a holder of either credential stand in for the other.
- `IBEX_CONTEXT_GRPC_TARGET` must resolve exclusively to loopback when context is enabled, because the token travels in cleartext metadata.
- `IBEX_CONTEXT_ENABLED=true` with a non-empty target is rejected outside `IBEX_ENV=development` unless `IBEX_CONTEXT_COLOCATED=true`. The context server serves plaintext only, so any other profile must assert co-location (shared network namespace, loopback IP literal, ADR-0097 §4). The opt-in never relaxes the loopback-target rule.
- The proxy probes the server's caller authentication at startup and fails closed when the token is rejected. A rejected or unreachable context server still fails open per request: chat proceeds with directive-only context and `X-IBEX-Context-Fallback: true`.

This closes unauthenticated reachability, not per-user identity: the token is a shared secret and authenticates only the hop. Protected profiles also independently verify the proxy-forwarded signed policy snapshot (ADR-0102) and bind the principal fields; `PrincipalContext` itself remains unsigned and development without keys keeps the legacy unsigned compatibility path, where a token holder can still assert any principal. There is no TLS, per-user token validation, live revocation propagation, or replay within the freshness window; tenant isolation remains a proxy-side property.

**BYOK (Bring your own key) — Phase 4:**

- Org-scoped provider credentials use Auth envelope encryption (`IBEX_CREDENTIALS_MASTER_KEY`); see §10 and [ADR-0074](adr/0074-provider-credential-storage.md). Keys are never returned to clients or logged.

---

## 10) Auth Service Variables (Phase 1)

Used by: **auth** (`services/auth`)

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `POSTGRES_DSN` | Yes | (none) | Postgres DSN (`postgres://ibex_auth:…` in the v1 profile) | Secret. The service refuses to start unless the connection login is `ibex_auth`, not the owner and not a superuser (`services/auth/cmd/auth/login.go`:57-84) |
| `IBEX_AUTH_LIFECYCLE_TOKEN` | Outside development, when TOTP or a JWT signing key is configured | (empty) | API-to-AuthService credential for `ValidateOperatorSession`, `RevokeOperatorSession`, `ConsumeStepUp` and `CreateSessionStepUpToken` only. It cannot mint a session. Held by API and the bootstrap one-shot; **AuthService does not receive the plaintext** | **Secret.** 32–512 bytes, distinct from `IBEX_AUTH_ISSUE_TOKEN`; bootstrap stores only its SHA-256 digest as the organization's `auth_lifecycle` row (`ibex_core.service_credentials`, migration `000082`; [ADR-0103](adr/0103-per-org-service-credentials.md), scope amended by [ADR-0107](adr/0107-console-agent-lifecycle-mutations.md)). Rotation replaces the digest; the old value stops validating immediately. API alias: `IBEX_API_AUTH_LIFECYCLE_TOKEN` |
| `IBEX_AUTH_ISSUE_TOKEN` | Outside development, when TOTP or a JWT signing key is configured | (empty) | API-to-AuthService credential for `IssueOperatorSession` only. It cannot validate, revoke, or consume a step-up proof. Held by API and the bootstrap one-shot; **AuthService does not receive the plaintext** | **Secret.** 32–512 bytes, distinct from `IBEX_AUTH_LIFECYCLE_TOKEN`; bootstrap stores only its SHA-256 digest as the organization's `auth_issue` row. API alias: `IBEX_API_AUTH_ISSUE_TOKEN` |
| `REDIS_URL` | No | (empty) | Redis for token-revocation PUBLISH (`ibex:token:revocations`) **and** ValidateToken peer rate limiting (`ratelimit:auth:validate:*`). Empty → Noop publisher + Noop ValidateToken rate limit (private-network assumption). Proxies with empty Redis skip auth-cache wrap (immediate revoke via gRPC); do not rely on LRU TTL alone. Must match proxy Redis when auth cache is active. | Secret if password present |
| `IBEX_AUTH_VALIDATE_RPM` | No | `6000` | Per-**proxy-host** calendar-minute cap on gRPC `ValidateToken` when `REDIS_URL` is set (key = peer IP/host after stripping port). All ValidateToken calls from that host — valid and invalid — share one counter. Size to peak legitimate proxy RPS×60, not only abuse thresholds (~100 RPS at default 6000). Exceed → `RESOURCE_EXHAUSTED`. Redis check errors fail-open with WARN. | Defense-in-depth; ValidateToken remains an internal RPC |
| `IBEX_PORT` | No | `8081` | HTTP port for `/health`, `/ready`, `/metrics` | |
| `IBEX_GRPC_PORT` | No | `9091` | gRPC listen port for `AuthService` | Internal only; TLS 1.2+ outside development (ADR-0097 §4) |
| `IBEX_AUTH_GRPC_TLS_CERT_FILE` | Conditional | (empty) | PEM server certificate for the AuthService gRPC listener | Required with the key outside development; startup fails without a valid pair. Not secret |
| `IBEX_AUTH_GRPC_TLS_KEY_FILE` | Conditional | (empty) | PEM private key for the AuthService gRPC listener | **Secret.** Required with the certificate outside development; never log or ship to another service |
| `IBEX_SHUTDOWN_TIMEOUT` | No | `30s` | Graceful shutdown drain | |
| `IBEX_ENV` | Yes | (none; required explicitly) | `development` \| `staging` \| `production` | Missing/empty is rejected. Outside `development` the gRPC listener requires the TLS pair; clients must set `IBEX_AUTH_GRPC_CA_FILE` to trust the per-install CA |
| `IBEX_SERVICE_NAME` | No | `auth` | Service name for logs/telemetry | |
| `IBEX_LOG_LEVEL` | No | `INFO` | `DEBUG` \| `INFO` \| `WARN` \| `ERROR` | |
| `IBEX_BOOTSTRAP_PAT_FILE` | Yes (bootstrap command) | (none) | File path for the one-time admin PAT, created atomically with mode `0600` before the transaction commits. The profile sets `/run/ibex/bootstrap.pat` on a host bind mount; retrieve it with `make v1-bootstrap-pat` | Secret-bearing file; the bootstrap process never logs or prints it. Required so the command cannot fall back to stdout. `make v1-bootstrap-pat` prints it to the operator's terminal: do not capture that output in CI or a job log |
| `IBEX_V1_BOOTSTRAP_DIR` | No | `infra/compose/v1-single-node/bootstrap` | Host directory bind-mounted at `/run/ibex` for the v1 profile, resolved and created at mode `0700` by `infra/scripts/lib/v1-bootstrap-dir.sh`. Empty selects the profile default. An override must be a canonical absolute path inside `HOME`, `XDG_STATE_HOME`, `XDG_RUNTIME_DIR` or `TMPDIR`, owned by the operator, with no symlink component; the profile directory is reserved for the ordinary install and refused as an override. `infra/scripts/dev-tool.sh v1 bootstrap-dir` prints it and `v1 bootstrap-binds` prints the rendered bind | Not a secret, but the directory holds `bootstrap.pat` (0600) until the operator consumes it. Isolated runs (the C2b/B2 journey) must use their own directory; a Compose mis-render cannot write the profile PAT |
| `IBEX_BOOTSTRAP_ORG_NAME` / `_ORG_SLUG` / `_USER_EMAIL` / `_USER_NAME` / `_AGENT_NAME` / `_AGENT_SLUG` / `_PAT_NAME` | No | `IBEX Harness` / `ibex` / `owner@ibex.local` / `Owner` / `Default Agent` / `default` / `Bootstrap PAT` | First-run identity inputs for the one-shot `bootstrap` command | Non-secret; slug and email shapes are validated before SQL |
| `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` | No | (empty) | Optional JSON list of per-agent memory service tokens for the one-shot `bootstrap` command: `[{"org_id":"<uuid>","agent_id":"<uuid>","token":"ibex_pat_..."}]`. Entries must belong to the bootstrapped organization and are reconciled into `service_token` rows named `memory-agent-service` (one per active agent, `MemoryRead\|MemoryWrite`, migration `000088`) and sealed into `ibex_core.agent_memory_credentials` (migration `000103`, ADR-0108). Requires an existing organization, so the first bootstrap run creates the org and a later run with this map adds per-agent rows. When `IBEX_MEMORY_CREDENTIAL_KEY` is set, bootstrap auto-mints and seals a token for the default agent when the map has no entry for it, and every run sweeps inactive/deleted agents (revoking the managed token and deleting its sealed row). Context and worker in the v1 profile's `db` mode resolve the sealed rows and need no token maps; the env-mode maps are legacy. Removing an entry for an active agent does not revoke its row; archive/delete does | **Secret.** Validated with the shared memory-credential contract; bootstrap hashes the token with Argon2id before opening its transaction and never prints or logs the value. The operator prints one entry with `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID` |
| `IBEX_MEMORY_CREDENTIAL_KEY` | Yes in v1 profile; required in `db` credential mode | (empty) | Base64-encoded 32-byte AES-256-GCM key that seals/unseals per-agent memory credentials in `ibex_core.agent_memory_credentials`. Held only by bootstrap, context, and worker; **separate** from `IBEX_CREDENTIALS_MASTER_KEY` (provider keys, Auth-only). Generated by `make v1-secrets`; `--force` preserves it | **Secret.** Never logged or echoed. Losing it makes every sealed row undecryptable and DB lookup fails closed; rotation is a destructive re-seal via bootstrap (`RUNBOOK-credential-rotation.md`). A holder of the key plus DB access can decrypt every active credential |
| `IBEX_MEMORY_CREDENTIAL_KEY_ID` | No | `v1` | Key identifier recorded on each sealed row and matched by bootstrap/context/worker; no key ring (a row with a different key id fails lookup) | Rotation metadata only; pattern `^[a-z0-9][a-z0-9._-]*$`, max 64 |

### Session RPC contract (API → AuthService)

The two credentials above are not interchangeable, and one gRPC metadata key carries the target org the call is for. The value is bound per organization by its `ibex_core.service_credentials` row; no install-wide static secret is accepted.

| Element | Value | Enforced at |
|---|---|---|
| Service bearer | `IBEX_AUTH_LIFECYCLE_TOKEN` or `IBEX_AUTH_ISSUE_TOKEN` (or the matching per-org entry in `IBEX_API_AUTH_CREDENTIALS`), sent as exactly one `x-ibex-service-token` metadata entry | SHA-256 digest lookup through `ibex_core.auth_find_service_credential_by_hash(bytea)`; unknown, revoked, inactive-org, or wrong-purpose rows are refused (`services/auth/internal/grpc/authz.go`) |
| Purpose | `auth_lifecycle` only for Validate/Revoke/ConsumeStepUp/CreateSessionStepUpToken; `auth_issue` only for IssueOperatorSession | Wrong-purpose credential is `PermissionDenied` and never falls through to PAT authentication |
| Org assertion | `x-ibex-expected-org` — exactly one non-empty value, required on **all five** service-path methods (including IssueOperatorSession) | Missing/empty/duplicate is `PermissionDenied` ("missing expected org assertion") |
| Org comparison | the credential row's org must equal the asserted org; the asserted org must equal the verified session/refresh claims' org | mismatch is `PermissionDenied`; refresh checks the claims org before `RefreshPair`, so a wrong-org call does not consume or rotate the family |

A call with a service header that is malformed or invalid is refused (`Unauthenticated`), not downgraded to the PAT path; a database lookup failure is `Unavailable`. Credential validation does one indexed digest lookup per service call; the Argon2id user-PAT path is unchanged. A compromised single-node API/context process still holds the credentials of every org it serves and could select another served credential; per-org credentials limit a single leaked credential to one org and turn a wrong-org call into a refusal, while workload identity/mTLS remains out of scope. Rotation is an atomic replace (single active value per org and purpose) requiring a coordinated restart; a revoked row is never resurrected with the same value. See [ADR-0103](adr/0103-per-org-service-credentials.md).

### gRPC (internal ValidateToken)

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| _(see `IBEX_GRPC_PORT` above)_ | | | | |

### Token hashing

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `IBEX_TOKEN_HASH_ALGO` | No | `argon2id` | Hash algorithm for stored tokens | Must stay argon2id |
| `IBEX_ARGON2_MEMORY_KIB` | No | `65536` | Argon2 memory | Tune for security |
| `IBEX_ARGON2_TIME` | No | `3` | Argon2 iterations | |
| `IBEX_ARGON2_PARALLELISM` | No | `4` | Argon2 parallelism | See [ADR-0010](../engineering/adr/0010-cryptography-policy.md) |

### Provider credential envelope (KEK)

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `IBEX_CREDENTIALS_MASTER_KEY` | Conditional | (empty) | Base64-encoded 32-byte AES-256 KEK for sealing org provider API keys | **Secret.** Required when `IBEX_ENV=production`. Auth-only; never ship to API/proxy |
| `IBEX_CREDENTIALS_MASTER_KEY_ID` | No | `v1` | Logical KEK version stored with each sealed blob | Rotation metadata only |
| `IBEX_AUTH_POLICY_SIGNING_KEY_PEM` | Conditional | (empty; issuance fails closed with `FailedPrecondition`) | PEM RSA private key (PKCS#1 or PKCS#8, ≥2048 bits) minting `policy-snapshot.v1` envelopes for `IssuePolicySnapshot` (GAP-002). Required outside development; matching public key ships to the proxy as `IBEX_PROXY_POLICY_PUBLIC_KEYS`/`_FILE` and to context as `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE` (same generated `policy_public_keys.json`; no new keyset) | **Secret.** Auth-only; never log or ship to proxy/context/console |
| `IBEX_AUTH_POLICY_SIGNING_KEY_FILE` | Conditional | (empty) | Path to the policy-signing PEM, used when `IBEX_AUTH_POLICY_SIGNING_KEY_PEM` is empty | **Secret.** Inline PEM wins; a set-but-unreadable file fails startup. File mode 0600 |
| `IBEX_AUTH_POLICY_SIGNING_KEY_ID` | No | `v1` | Policy-signing key id stamped into the envelope `key_id` for rotation | Public metadata |
| `IBEX_AUTH_POLICY_EPOCH` | No | `1` | Effective policy epoch stamped into snapshots; consumers reject below `IBEX_PROXY_POLICY_MIN_EPOCH` | Raise on authority/policy-generation change |

Auth stores ciphertext only. Management API validate-before-store then calls `CreateProviderCredential`; proxy resolves via `GetProviderCredential` with a 30s cache ([ADR-0074](adr/0074-provider-credential-storage.md)).

### Management API (`services/api`)

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `IBEX_API_DATABASE_URL` | for ready | (none) | Python Management API async Postgres DSN (`postgresql+asyncpg://...`) | Secret; do not substitute Go `POSTGRES_DSN` here |
| `IBEX_AUTH_GRPC_ADDR` / `IBEX_API_AUTH_GRPC_ADDR` | Yes | `127.0.0.1:9091` | Auth ValidateToken gRPC target | Internal; port 9091 is Auth gRPC (8081 is Auth HTTP) |
| `IBEX_API_AUTH_TIMEOUT_MS` | No | `50` | Auth call deadline (ms); the token validator used for bearer-authenticated requests floors at 200 ms because a real Argon2id verify exceeds 50 ms | Fails closed (HTTP 503) when the auth call times out |
| `IBEX_API_AUTH_CREDENTIALS` | No | (empty; legacy single-org env pair is used only when the map is empty) | Optional JSON list of per-org AuthService credential pairs: `[{"org_id":"<uuid>","lifecycle_token":"...","issue_token":"..."}]`. Selected by exact org id for each lifecycle/issue call. A non-empty map is exact-org-only: an org absent from the map fails closed with the generic invalid-session error (no org-configuration oracle) and never falls back to the legacy `IBEX_AUTH_LIFECYCLE_TOKEN`/`IBEX_AUTH_ISSUE_TOKEN` pair, rather than borrowing another org's credential. The legacy pair is used only when the map is empty or absent; when both the map and legacy values are configured the map wins, the legacy values are ignored, and startup emits one warning naming only the env vars (removing a pair from the map now fails that pair, so include every served org) | **Secret.** 32–512 bytes per token, distinct within and across entries; JSON validated at startup without echoing values; `SecretStr`/private mapping excluded from repr and dumps. The complete legacy pair is validated only when the map is empty; a legacy value present alongside a non-empty map is still size-validated (and must differ when both are present) but ignored |
| `IBEX_API_SERVED_ORGS` | No | (unset; defaults to the exact keys of a non-empty `IBEX_API_AUTH_CREDENTIALS`, or unrestricted legacy mode when that map is empty) | Optional JSON list of canonical lowercase org UUIDs this API process serves: `["<uuid>", ...]` (max 256, no duplicates). Enforced process-wide: PAT/bearer validation (`require_token`, operator login, `/me` bearer, step-up) rejects an out-of-scope org with the existing generic 401 `INVALID_TOKEN` response (same message as an invalid token, before rate limiting, session issuance, DB work, or AuthService); `_service_token_for` checks membership before choosing a mapped credential or the legacy pair and raises the same generic `invalid session credential` as a missing credential with no AuthService call and no org-existence oracle. Startup refuses any `IBEX_API_AUTH_CREDENTIALS` entry outside an explicit scope; an explicit non-empty list also restricts the legacy pair to its listed orgs. An explicit `[]` is refused (fail-closed), as are malformed entries and duplicates | Not a secret; errors name only the env var/index/field, never token values. No credential/token values are logged or echoed in startup errors |
| `IBEX_AUTH_GRPC_CA_FILE` | Outside development | (empty) | PEM CA bundle used to verify the AuthService gRPC certificate | Required outside development; every API AuthService channel uses TLS 1.2+ with that CA. Development may omit it for the trust-gated plaintext path |
| `IBEX_API_REDIS_URL` | Yes outside development for operator sessions and login/management rate limiting | (empty) | Org suspend + `ratelimit_config_updates:{org_id}` + `model_policy_updates:{org_id}` publish; live RPM counter GET; operator SSE fan-in; shared login/management rate-limit store. Development without it uses a per-process in-memory limiter (development only, not shared across instances). | Secret if password present; the URL is never logged or returned. Alias: `REDIS_URL`; `IBEX_API_REDIS_URL` wins when both are set. Missing or unavailable store outside development fails closed (503 `SERVICE_DEGRADED`; `/ready` returns 503) |
| `IBEX_API_RATE_LIMIT_DEFAULT_RPM` | No | `60` | Platform default when no `rate_limit_overrides` row | Matches proxy default |
| `IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE` | No | `30` | Per-peer login attempts per fixed calendar-minute window (60 s) on `POST /v1/operator/session/login`; range 1–1,000,000 | Peer bucket derives from the ASGI client host only and is pseudonymized with an unkeyed, truncated SHA-256 (pseudonymization, not non-reversible secrecy: host addresses are enumerable); source port and `X-Forwarded-For`/`Forwarded`/`X-Real-IP` are ignored. Key namespace `ratelimit:api:login:{peer_digest}:{window}` is a documented pre-auth global bucket with no tenant identity. Behind a shared loopback/BFF/edge transport peer all callers share one login bucket, not per-end-user IP. Over limit: 429 `RATE_LIMITED` with `Retry-After`; no body parse, validator call, or cookie issuance |
| `IBEX_API_RATE_LIMIT_MANAGEMENT_PER_MINUTE` | No | `600` | Per-organization authenticated management requests per fixed calendar-minute window (60 s); range 1–1,000,000 | Charged once per request against the verified org UUID (`ratelimit:{org_uuid}:api_management:{window}`, org UUID second segment per the repository `ratelimit:` convention). Ordinary bearer/operator routes return 401 before the limiter and CSRF returns 403 before route logic; `/me` validates then charges; every `/refresh` requires local token verification before org admission (unverifiable/malformed/issuer/audience/signature failures return 401 without charging; key-id mismatch 503; valid over-limit 429 before AuthService rotation); `/logout` charges locally verified claims before AuthService revocation (see note below). Malformed management JSON on a route that declares a JSON body returns 400 `VALIDATION_ERROR` before auth/limiter and is not charged; `/refresh` and `/logout` declare no request body, ignore a malformed JSON body, and charge locally verified tokens per their route ordering. Over limit: 429 `RATE_LIMITED` with `Retry-After` |
| `IBEX_API_RATE_LIMIT_REDIS_TIMEOUT_MS` | No | `250` | Per-call deadline (ms) for the Redis rate-limit Lua script; range 10–5000 | Redis errors/timeouts fail closed outside development with 503 `SERVICE_DEGRADED` (no `Retry-After`). Fixed-window Lua `INCR` + `EXPIRE` on first increment mirrors `packages/ratelimit/window.go`; key TTL is 90 s (window + 30 s) |
| `IBEX_API_CELERY_BROKER_URL` | for org DELETE | (none) | Celery broker for org deletion enqueue | |
| `IBEX_API_HOST` / `IBEX_API_PORT` | No | `127.0.0.1` / `8010` | Bind address | |
| `IBEX_API_DOCS_BASE_URL` | No | `https://docs.ibexharness.com` | Error `docs_url` prefix; shared body-limit `413` uses `{base}/errors/PAYLOAD_TOO_LARGE` | |
| `IBEX_API_MAX_REQUEST_BODY_BYTES` | No | `131072` | Default whole-body request cap for Management API routes (128 KiB), enforced before parsing by the shared ASGI `BodyLimitMiddleware` | Oversized body → `413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with standard envelope and one `X-Request-ID`; invalid/negative/conflicting `Content-Length` → `400 VALIDATION_ERROR` (`"Invalid Content-Length header"`); body/content not logged. See `engineering/API_DOCUMENTATION.md` "Request body limits (413 PAYLOAD_TOO_LARGE)" |
| `IBEX_API_MAX_RATE_CARD_VERSION_REQUEST_BODY_BYTES` | No | `2097152` | Whole-body cap for `POST /v1/organizations/{org_id}/rate-cards/{card_id}/versions` (2 MiB) | Overrides the API default on that route; 2.07× headroom over the largest documented rate-card payload (~1,013,772 escaped bytes) |

Login and management rate limiting share one fixed 60-second calendar window implementation (Lua `INCR` plus
`EXPIRE` on the first increment; 90-second key TTL, mirroring `packages/ratelimit/window.go`). Login keys are
`ratelimit:api:login:{peer_digest}:{window}` and management keys are
`ratelimit:{org_uuid}:api_management:{window}`; keys never contain raw peer addresses, PATs, cookies, emails, or
headers. Tenant-bearing management keys keep the verified org UUID as the second key segment under the repository
`ratelimit:` namespace, matching `packages/ratelimit`, `packages/mcp_runtime` (`ratelimit:{org_id}:{scope}:{minute}`),
and `rate_limit_publish.py` (`ratelimit:{org_id}:rpm:{minute}`); no existing proxy/MCP key layout is migrated. The
login bucket has no verified tenant before authentication and is a documented pre-auth global key (no tenant payload);
the peer host is pseudonymized with an unkeyed, truncated SHA-256, which is pseudonymization rather than
non-reversible secrecy because host addresses are a small predictable space. Outside development, when `IBEX_API_REDIS_URL` (or the `REDIS_URL` alias) is unset, startup logs
`rate_limit_redis_not_configured` without the URL and login/authenticated management requests fail closed with 503
`SERVICE_DEGRADED` (no `Retry-After`, and `/ready` returns 503). A configured-but-unreachable Redis does not emit
that startup log; requests fail closed at request time with the same 503 and `/ready` checks the store and returns
503. Development without `IBEX_API_REDIS_URL` uses a per-process, bucket-capped in-memory limiter for login and
management requests (not shared across instances). Login rejection returns 429 `RATE_LIMITED` with `Retry-After`
before request body parsing, validation, or cookie issuance; malformed login requests are still charged by the
middleware before body parse and may receive 429 when the bucket is full. Management rejection returns 429 with
`Retry-After` after authentication and before route side effects; on routes that declare a JSON body, FastAPI parses
the body before request dependencies, so malformed management JSON returns the API validation error (400
`VALIDATION_ERROR`; FastAPI's default 422 is mapped by the shared envelope) before authentication or the limiter and
is not charged, while parseable or empty-body requests follow auth → limiter → route ordering with the session
exceptions below. `/refresh` and `/logout` declare no request body: they ignore a malformed JSON body and follow
their route ordering (refresh verifies and charges the org bucket before rotation; logout charges locally verified
claims before revocation).
Every `/refresh` must pass local refresh-token verification (signature, header, key id, issuer, audience, kind, and
temporal claims) before the org bucket is charged and before AuthService rotation or any cookie mutation; a locally
verified token over quota receives 429 before AuthService rejects or rotates it. Malformed, unsupported-alg,
bad-signature, wrong-issuer/audience, expired, or wrong-kind refresh tokens fail closed with 401 `INVALID_TOKEN` before
the limiter or AuthService without charging, so same-kid key-set drift cannot bypass admission; a detected RS256 key-id
mismatch fails closed with 503 `SERVICE_DEGRADED` (`session verification key mismatch`) before rotation and sends no
`Set-Cookie`; missing verification material uses the existing 503 configuration semantics. If admitted, AuthService
remains authoritative for revocation, family/one-use state, and the actual rotation (dev uses local HMAC issuance).
`/logout` charges locally verified claims before non-dev revocation, so over-quota can return 429 before AuthService
revocation rejection; dev missing/invalid cookies still clear. When Redis is configured,
`/ready` checks status plus a bounded read/write probe (`SET ibex:api:ready:{hex} 1 PX 1000`, isolated from
rate-limit buckets). Because the login bucket uses only the ASGI client host and ignores forwarding headers (API
launch commands pass `--no-proxy-headers` so uvicorn cannot rewrite `scope["client"]` from caller-supplied headers),
a shared loopback/BFF/edge transport peer is one bucket covering all of its callers rather than per-end-user IPs;
tune `IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE` accordingly. Trusted-loopback `X-Forwarded-Proto` is used only to set URL
scheme for slash redirects and never changes peer/bucket identity or login response cookie attributes.

### JWT signing and verification

The supported model has **one active Auth signing key and one active `kid`**; there is no supported previous-key grace window or keyset. Auth signs session JWTs with `JWT_PRIVATE_KEY_PEM`/`JWT_PRIVATE_KEY_FILE` and emits `kid=v1` today (Auth has no session-JWT key-id environment override), and Auth verifies only against its single active public key. The API verifies with `DASHBOARD_JWT_PUBLIC_KEYS_PEM`/`DASHBOARD_JWT_PUBLIC_KEYS_FILE` and requires the token header `kid` to equal `JWT_KEY_ID` (default `v1`); its local RS256 verifier tries each key in a concatenated PEM until a signature verifies, so operators must **replace** the PEM with the single new public key and must **not append old keys** as a grace mechanism. Outside development, API session validation delegates to Auth, so Auth's single active key is authoritative. Rotation is a coordinated Auth+API container recreation with updated configuration. The supported v1-single-node profile configures JWT keys only as mounted file secrets (`infra/compose/v1-single-node/secrets/jwt_private.pem` and `jwt_public.pem`, mounted as `/run/secrets/jwt_private.pem` and `/run/secrets/jwt_public.pem`); its `.env` does not set or interpolate `JWT_PRIVATE_KEY_PEM` or `DASHBOARD_JWT_PUBLIC_KEYS_PEM`. Replacing file contents does not change Compose configuration, so `make v1-up` alone does not recreate containers on file-content changes: stop with `make v1-down` (volumes preserved), replace both files, then run `make v1-up` to create fresh containers. The inline PEM variables apply only to other deployments whose container environment actually sets them; those deployments must update env/deployment config and recreate Auth and API through their own tooling (plain `docker compose restart` does not apply env changes), and deployments using file mounts must explicitly force-recreate after replacing files. Old tokens fail at Auth outside development, and existing sessions/refresh tokens require re-authentication. See [runbooks/RUNBOOK-credential-rotation.md](runbooks/RUNBOOK-credential-rotation.md).

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `JWT_ISSUER` | Yes | `ibex-harness` | Issuer claim (Auth and API) | Must be stable |
| `JWT_AUDIENCE` | Yes | `ibex-dashboard` | Audience claim (Auth and API) | Strict in prod |
| `JWT_ACCESS_TOKEN_TTL` | No (Auth) | `15m` | Auth access-token TTL (Go duration string) | Short-lived |
| `JWT_REFRESH_TOKEN_TTL` | No (Auth) | `168h` (7 days) | Auth refresh-token TTL (Go duration string) | Rotate refresh tokens |
| `JWT_STEP_UP_TOKEN_TTL` | No (Auth) | `5m` | Auth step-up-token TTL (Go duration string) | Short-lived |
| `JWT_ACCESS_TOKEN_TTL_SECONDS` | No (API) | `3600` | API access-token TTL (seconds) | Short-lived |
| `JWT_REFRESH_TOKEN_TTL_SECONDS` | No (API) | `2592000` | API refresh-token TTL (seconds) | Rotate refresh tokens |
| `JWT_PRIVATE_KEY_PEM` | Yes (auth only) | (none) | RS256 signing key (other deployments only; v1-single-node uses `JWT_PRIVATE_KEY_FILE`) | Secret; only auth service |
| `JWT_PRIVATE_KEY_FILE` | Yes (auth only; file form) | (empty) | Path to the RS256 signing PEM, used when `JWT_PRIVATE_KEY_PEM` is empty; replace the file then explicitly recreate Auth (in v1-single-node stop with `make v1-down`, replace the file, run `make v1-up`; `make v1-up` alone does not recreate on file-content changes) | **Secret.** Inline PEM wins; a set-but-unreadable file fails startup |
| `DASHBOARD_JWT_PUBLIC_KEYS_PEM` | Yes when verifying RS256 (API) | (none) | Public key PEM for verifying Auth-issued session/step-up JWTs (other deployments only; v1-single-node uses `DASHBOARD_JWT_PUBLIC_KEYS_FILE`); local verifier accepts concatenated keys for matching `kid`, but replace with the single new key and do not append old keys as grace | Server-only; no supported previous-key grace; outside development API delegates to Auth's single active key |
| `DASHBOARD_JWT_PUBLIC_KEYS_FILE` | Yes when verifying RS256 (API; file form) | (empty) | Path to the public-key PEM, used when the inline PEM is empty; replace the file contents with the single new public key then explicitly recreate API (in v1-single-node stop with `make v1-down`, replace the file, run `make v1-up`; `make v1-up` alone does not recreate on file-content changes) | Inline PEM wins; a set-but-unreadable or empty file fails startup. Server-only; do not append old keys as grace |
| `JWT_KEY_ID` | No (API) | `v1` | Expected `kid` in Auth-issued JWTs; alias `IBEX_API_JWT_KEY_ID` | Must match Auth's active `kid`; mismatch rejects the token; no supported previous-key grace |

**Not read by any service (unsupported; do not configure):** `JWT_PUBLIC_KEYS_PEM`, `JWT_KEY_ID_CURRENT`, `JWT_KEYSET_GRACE_SECONDS`. They were documented as a multi-key grace keyset that is not implemented. The API-local verifier may load a concatenated PEM and tries each key after checking `kid == JWT_KEY_ID`, but there is no supported previous-key grace: replace the PEM with the single new public key and do not append old keys. Auth verifies only its single active public key.

### OIDC / Keycloak (Enterprise SSO)

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `OIDC_ENABLED` | No | `false` | Enable OIDC login | |
| `OIDC_ISSUER_URL` | Conditional | (none) | Keycloak issuer URL | Sensitive configuration |
| `OIDC_CLIENT_ID` | Conditional | (none) | OIDC client id | |
| `OIDC_CLIENT_SECRET` | Conditional | (none) | OIDC client secret | Secret |
| `OIDC_REDIRECT_URL` | Conditional | (none) | Dashboard redirect URL | Must match provider |
| `OIDC_GROUP_CLAIM` | No | `groups` | Claim name for groups | |
| `OIDC_ROLE_MAPPING_JSON` | No | (none) | JSON mapping group->role | Avoid hardcoding |

### MFA

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `MFA_REQUIRED_FOR_ADMIN_ACTIONS` | No | `true` | Enforce MFA for privileged actions |
| `MFA_TOTP_WINDOW_STEPS` | No | `1` | TOTP drift window (steps) |
| `MFA_CHALLENGE_TTL_SECONDS` | No | `300` | MFA challenge validity (5 min) |

---

## 10b) Relay Service Variables (GAP-011, issue #1002)

Used by: **relay** (`services/relay`). Default-off evidence relay daemon. See
[ADR-0085](../engineering/adr/0085-evidence-relay-daemon-and-session-fence.md).

| Variable | Required | Default | Description | Security Notes |
|----------|----------|---------|-------------|----------------|
| `IBEX_ENV` | Yes | (none; required explicitly) | Runtime profile: `development`, `staging`, or `production` | Missing/empty is rejected |
| `IBEX_RELAY_ENABLED` | No | `false` | Explicit gate. Disabled exits `0` without connecting. Accepts `1/true/yes/on` or `0/false/no/off` | Enabling requires both DSNs; fail closed otherwise |
| `IBEX_RELAY_POSTGRES_DSN` | When enabled | (empty) | Outbox authority; pool is pinned to `ibex_evidence_relay` per connection and `current_user` is asserted at startup | **Secret.** Login role must be a member of `ibex_evidence_relay` (deployment prerequisite) |
| `IBEX_RELAY_CLICKHOUSE_DSN` | When enabled | (empty) | Projection sink (non-production pilot; G4-gated) | **Secret.** |
| `IBEX_RELAY_ALLOWED_ORG_IDS` | When enabled | (empty) | Tenant allowlist for outbox claim/recover/mark, canonical comma-separated UUIDs, 1–256 distinct non-nil IDs; bound through the `000087` filtered helpers | Validated even while disabled; both allowlists must be set together. Rows outside the list are never claimed or mutated. A least-privilege bound, not an authentication boundary: a compromised relay credential can supply its own list |
| `IBEX_RELAY_ALLOWED_AGENT_IDS` | When enabled | (empty) | Agent allowlist; a row must bind to an `evidence_runs` row in the same org with a non-null allowed agent that belongs to that org | Validated even while disabled; missing/mismatched run or agent fails closed (not claimed) |
| `IBEX_RELAY_POLL_INTERVAL` | No | `2s` | Idle poll interval | Bounds `500ms`–`5m` |
| `IBEX_RELAY_BATCH_SIZE` | No | `32` | Rows claimed per cycle | Bounds `1`–`256` |
| `IBEX_RELAY_MAX_ATTEMPTS` | No | `8` | Attempts before a row is poisoned | Bounds `1`–`100` |
| `IBEX_RELAY_RECOVER_AFTER` | No | `60s` | Stale in-flight recovery age | Bounds `1s`–`1h` |
| `IBEX_RELAY_OPERATION_TIMEOUT` | No | `30s` | Per-cycle dependency deadline | Bounds `1s`–`5m` |
| `IBEX_RELAY_ERROR_BACKOFF` | No | `5s` | Error backoff base (doubles, capped at `1m`) | Bounds `500ms`–`1m` |
| `IBEX_PORT` | No | `8081` | HTTP listen port (`/health`, `/ready`, `/metrics`) | Operational endpoints for the trusted network; do not expose publicly. No separate request-auth credential exists (GAP-011 owner decision) |
| `IBEX_SHUTDOWN_TIMEOUT` | No | `30s` | Graceful shutdown drain | Abandoned in-flight claims are left to the next cycle's stale recovery (`IBEX_RELAY_RECOVER_AFTER`), not released at shutdown |

---

## 11) Context / Memory / Embedding / Tokenizer Variables

**Phase timing (planning baseline):** embedder + tokenizer → **2.5**; memory substrate → **3**;
context assembly + extraction enqueue → **3.5**; hybrid/graph retrieval knobs → **5**.

Used by: **memory**, **context**, **embedder**, **tokenizer-service** (optional), **workers**, **proxy** (clients)

### Embedding profile (deployment-time)

Profile chooses model **and** dimensionality together. Switching profiles requires a re-embed /
migration — do not mix dims in one pgvector column.

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_EMBEDDING_PROFILE` | **Shipped 2.5.G4.M1** | `cpu` | `cpu` \| `gpu` \| `hosted` | Deployment choice, not per-request |
| `IBEX_EMBEDDING_MODEL` | No | profile-dependent | Model id (e.g. `BAAI/bge-m3`, `all-MiniLM-L6-v2`, `text-embedding-3-large`) | **Shipped 2.5.G4.M1:** validated at embedder startup |
| `IBEX_EMBEDDING_DIM` | No | profile-dependent | Vector dimensionality (e.g. `1024` for bge-m3, `384` for MiniLM) | **Shipped 2.5.G4.M1:** validated at embedder startup |
| `IBEX_EMBEDDING_MODEL_REVISION` | No | (none) | Weights revision of the embedding model this deployment serves: commit sha, digest, or tag (max 128 chars) | **W10.3:** trimmed; empty means "this deployment does not distinguish revisions". When set it is part of the Redis cache digest `{org_id}:embed:v1:{sha256}`, so pointing the same `IBEX_EMBEDDING_MODEL` id at different weights turns old entries into misses (recomputed, never served) instead of reusing them. Unset ⇒ digest byte-identical to 2.5.G4.M4, so no cached vector is invalidated. Refused at startup above 128 chars. |
| `IBEX_EMBEDDING_API_TOKEN` | **Required at embedder startup** | (none) | Bearer token for internal `POST /v1/embed` | **Shipped 2.5.G4.M2.** Probes `/health` and `/ready` stay unauthenticated. Never logged. |
| `IBEX_EMBEDDING_TEI_BASE_URL` | **Required for `gpu` profile** | (none) | TEI sidecar base URL (HTTPS by default) | **Shipped 2.5.G4.M2.** Fail-closed: gpu without URL fails startup (service never becomes ready). Cleartext only with `TEI_ALLOW_INSECURE`. |
| `IBEX_EMBEDDING_TEI_ALLOW_INSECURE` | No | `false` | Allow cleartext TEI URLs (compose/dev only) | **Shipped 2.5.G4.M2.** Forbidden together with `TEI_API_KEY`. |
| `IBEX_EMBEDDING_TEI_API_KEY` | No | (none) | Optional Bearer token for TEI auth — **never logged** | **Shipped 2.5.G4.M2.** Some TEI deployments require this. HTTPS only. |
| `IBEX_EMBEDDING_TEI_TIMEOUT_SECONDS` | No | `30.0` | Read timeout for TEI `/embed` requests (seconds) | **Shipped 2.5.G4.M2.** |
| `IBEX_EMBEDDING_TEI_CONNECT_TIMEOUT_SECONDS` | No | `2.0` | Connect timeout for TEI requests (seconds) | **Shipped 2.5.G4.M2.** |
| `IBEX_EMBEDDING_TEI_MAX_RETRIES` | No | `2` | Max retry attempts for transient TEI errors (0 = no retries) | **Shipped 2.5.G4.M2.** Only retries 429/502/503/network errors. |
| `IBEX_EMBEDDING_TEI_HEALTH_TIMEOUT_SECONDS` | No | `30.0` | Total seconds to wait for TEI `/health` to pass on startup | **Shipped 2.5.G4.M2.** Fail-closed on timeout. |
| `IBEX_EMBEDDING_HOSTED_PROVIDER` | No | `openai` | `openai` \| `cohere` \| `voyage` | **Shipped 2.5.G4.M3.** Voyage is accepted but fail-closed (not implemented). |
| `IBEX_EMBEDDING_HOSTED_API_KEY` | **Required for `hosted` profile** | (none) | Hosted provider API key | **Shipped 2.5.G4.M3.** `SecretStr`; never logged. No stub fallback without a key. |
| `IBEX_EMBEDDING_HOSTED_BASE_URL` | No | provider default | HTTPS override of the provider base URL | **Shipped 2.5.G4.M3.** HTTPS only; userinfo in the URL is rejected. Defaults: `https://api.openai.com/v1`, `https://api.cohere.com`. |
| `IBEX_EMBEDDING_HOSTED_TIMEOUT_SECONDS` | No | `30.0` | Read timeout for hosted embed requests | **Shipped 2.5.G4.M3.** |
| `IBEX_EMBEDDING_HOSTED_CONNECT_TIMEOUT_SECONDS` | No | `2.0` | Connect timeout for hosted requests | **Shipped 2.5.G4.M3.** |
| `IBEX_EMBEDDING_HOSTED_MAX_RETRIES` | No | `2` | Max retries for transient hosted errors | **Shipped 2.5.G4.M3.** Only 429/502/503 + transport/timeout. |
| `IBEX_EMBEDDING_CACHE_ENABLED` | No | `false` | Wrap active backend with Redis content-hash cache | **Shipped 2.5.G4.M4.** Default off so cpu/stub runs without Redis. Production compose should set `true` + Redis. |
| `IBEX_EMBEDDING_CACHE_TTL_SECONDS` | No | `86400` | Redis TTL for cached float32 vectors | **Shipped 2.5.G4.M4.** Org-scoped keys `{org_id}:embed:v1:{sha256…}`. |
| `IBEX_EMBEDDING_CACHE_REDIS_URL` | No | (falls back to `REDIS_URL`) | Optional dedicated Redis URL for embedder cache | **Shipped 2.5.G4.M4.** Schemes: `redis` / `rediss` / `unix`. |
| `IBEX_EMBEDDING_CACHE_REDIS_TIMEOUT_SECONDS` | No | `0.1` | Redis connect/read/write socket timeout | **Shipped 2.5.G4.M4.** Keep short so Redis never waits like TEI/OpenAI. |
| `REDIS_URL` | Conditional | (empty) | Shared Redis URL used when cache is enabled and `IBEX_EMBEDDING_CACHE_REDIS_URL` is unset | **Shipped 2.5.G4.M4** (embedder). Cache enabled without a URL → startup not ready. |
| `OPENAI_EMBEDDING_API_KEY` | No | (none) | Optional alias for `IBEX_EMBEDDING_HOSTED_API_KEY` when provider=`openai` | **Shipped 2.5.G4.M3.** Ignored for Cohere. Prefer the canonical `IBEX_EMBEDDING_HOSTED_API_KEY`. |

Preferred starting models in the roadmap: **GPU/prod** `bge-m3` (1024-dim); **CPU/dev** MiniLM (384-dim); **hosted** OpenAI `text-embedding-3-large` (or Cohere/Voyage as alternates).

### Tokenizer

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_TOKENIZER_MODE` | No | `local` | `local` \| `service` \| `dual` | **Shipped 2.5.G2.M1:** `local` only |
| `IBEX_TOKENIZER_SERVICE_URL` | Planned **2.5+** | (none) | Reserved for future service-mode tokenizer HTTP client | Deferred until service mode lands |
| `IBEX_TOKENIZER_TIMEOUT_MS` | Planned **2.5+** | (none) | Reserved for future service-mode count timeout | Deferred until service mode lands |
| `IBEX_TOKENIZER_ASSET_DIR` | No | (bundled) | Optional BPE override dir | Air-gapped friendly |

### Memory system knobs (Phase 3+)

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_MEMORY_DATABASE_URL` | Conditional | (none) | Postgres DSN for memory service | Required when vector store is used (`Settings.database_url`) |
| `IBEX_AUTH_GRPC_CA_FILE` | Outside development | (empty) | PEM CA bundle used to verify the AuthService gRPC certificate (`IBEX_AUTH_GRPC_ADDR`) | Required outside development; the memory ValidateToken channel uses TLS 1.2+ with that CA. Development may omit it for the trust-gated plaintext path |
| `IBEX_MEMORY_MAX_CONTENT_CHARS` | No | `10000` | Max memory size | |
| `IBEX_MEMORY_MAX_REQUEST_BODY_BYTES` | No | `262144` | Whole-body request cap for all memory HTTP routes (256 KiB), enforced before parsing by the shared ASGI `BodyLimitMiddleware` | Oversized body → `413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with standard envelope and one `X-Request-ID`; declared `Content-Length` over cap rejected without reading; chunked bodies counted and rejected at the same cap; invalid/negative/conflicting `Content-Length` → `400 VALIDATION_ERROR` (`"Invalid Content-Length header"`). 1.72× headroom over `POST /v1/memories` (~152,508 escaped bytes); all six routes fit |
| `IBEX_MEMORY_DOCS_BASE_URL` | No | `https://docs.ibexharness.com` | Base URL for error `docs_url` links | Shared body-limit `413` uses `{base}/errors/PAYLOAD_TOO_LARGE` when set |
| `IBEX_MEMORY_MAX_TAGS` | No | `20` | Max tags | |
| `IBEX_MEMORY_QUARANTINE_INJECTION_THRESHOLD` | No | `0.70` | Quarantine if injection risk > threshold | Prompt-injection only — not PII |
| `IBEX_MEMORY_PII_REDACT_MIN_CONFIDENCE` | No | `0.70` | PII findings at/above score are redacted; any below → `quarantined` | ADR-0054; distinct from injection threshold |
| `IBEX_MEMORY_PII_SPACY_MODEL` | No | `en_core_web_md` | spaCy CNN model for Presidio NER | `en_core_web_trf` forbidden (Semgrep) |
| `IBEX_MEMORY_DEDUP_EXACT_ENABLED` | No | `true` | Enable content-hash exact dedup on write path (ADR-0055) | |
| `IBEX_MEMORY_NEAR_DUPLICATE_SIM_THRESHOLD` | No | `0.92` | Near-duplicate cosine floor; candidates keep `similarity >` threshold | |
| `IBEX_MEMORY_NEAR_DUPLICATE_CANDIDATE_LIMIT` | No | `10` | Max near-dup candidates from `VectorStore.search` | |
| `IBEX_MEMORY_CONFLICT_DETECTION_ENABLED` | No | `true` | Run temporal conflict stage after near-dup (ADR-0056) | |
| `IBEX_MEMORY_VECTOR_SEARCH_MIN_SIMILARITY` | No | `0.70` | Default min similarity | |
| `IBEX_MEMORY_SEARCH_FALLBACK_ENABLED` | No | `true` | Supplement sparse vector hits with GIN full-text search when the vector page is short (m3.D.1) | Ignored for searchable queries when hybrid is on; metric `ibex_memory_search_fallback_total{triggered}` |
| `IBEX_MEMORY_CONFLICT_SUPPRESSION_ENABLED` | No | `true` | Drop the lower-ranked side of an unresolved conflict (pending escalation) from search and `/hot` results; off returns both sides | Scope is the memory service only: context assembly keeps its own collapse (ADR-0094). A page that suppression no longer shortens may also skip the full-text backfill; the 5.C.2 `full_graph` mode compares the two behaviours |
| `IBEX_MEMORY_SEARCH_HYBRID_ENABLED` | No | `false` | Run the GIN full-text channel in parallel with vector ANN for every searchable query and fuse by reciprocal rank fusion (5.A.1/5.A.2) | Metric: `ibex_memory_search_hybrid_total{vector,full_text}`; default-on waits for the 5.C.1 gold set |
| `IBEX_MEMORY_SEARCH_RRF_K` | No | `60` | Reciprocal rank fusion constant, `1..1000`; `score(d) = Σ 1/(k + rank)` (Cormack et al. 2009; Elasticsearch `rank_constant` default) | Only read when hybrid is enabled |
| `IBEX_MEMORY_HOT_CACHE_TTL_SECONDS` | No | `3600` | Cache TTL for hot memories | |
| `IBEX_HNSW_EF_SEARCH` | No | `64` | Default per-query HNSW `ef_search` | Tune from recall/latency benches; applied via `SET LOCAL` |
| `IBEX_MEMORY_EMBEDDING_BASE_URL` | No | `http://127.0.0.1:8004` | Embedder service base URL | Client: `app/clients/embedding.py` |
| `IBEX_EMBEDDING_API_TOKEN` / `IBEX_MEMORY_EMBEDDING_API_TOKEN` | Conditional | (none) | Bearer for `POST /v1/embed` | Never logged; same token space as embedder |
| `IBEX_MEMORY_EMBEDDING_TIMEOUT_SECONDS` | No | `30.0` | Embedder read timeout | |
| `IBEX_MEMORY_EMBEDDING_CONNECT_TIMEOUT_SECONDS` | No | `2.0` | Embedder connect timeout | |
| `IBEX_MEMORY_EMBEDDING_MAX_RETRIES` | No | `2` | Retries for 429/502/503 + transport | |
| `IBEX_MEMORY_EMBEDDING_MODEL` | No | `bge-m3` | Model id recorded on every vector the write path produces. The stored identity is `id`, or `id@revision` when `IBEX_MEMORY_EMBEDDING_MODEL_REVISION` is set | Non-empty; the composite must fit the 256-character `ibex_core.memories.embedding_model` column (`memories_embedding_model_len_chk`). This is the operator's declaration, not the embedder's reported `model_id` — nothing compares the two |
| `IBEX_MEMORY_EMBEDDING_MODEL_REVISION` | No | (empty) | Weights revision of the embedding model (digest, tag, or build), appended to the model id as `@revision` so two revisions cannot share one stored identity | Trimmed; empty means revisions are not distinguished and the recorded value stays the bare id (byte-identical to rows written before the setting existed). The composite is what a search fence must match |
| `IBEX_MEMORY_RERANK_ENABLED` | No | `false` | Cross-encoder rerank of the fused hybrid window via TEI `POST /rerank` (5.A.3) | Requires hybrid retrieval; metric `ibex_memory_rerank_total{result}` (`applied`, `degraded`, `emptied`, `skipped`) |
| `IBEX_MEMORY_RERANK_BASE_URL` | No | `http://127.0.0.1:8006` | TEI reranker base URL | Only read when rerank is enabled |
| `IBEX_MEMORY_RERANK_API_TOKEN` | No | (none) | Optional bearer for the reranker | Never logged |
| `IBEX_MEMORY_RERANK_TIMEOUT_MS` | No | `100` | Hard stop for the whole rerank stage (all `POST /rerank` batches); it does not bound the rest of the request | Lower it below the caller's remaining budget |
| `IBEX_MEMORY_RERANK_CONNECT_TIMEOUT_MS` | No | `50` | Reranker connect timeout | |
| `IBEX_MEMORY_RERANK_MAX_RETRIES` | No | `0` | Retries inside the rerank budget | `0` keeps the read path inside its deadline |
| `IBEX_MEMORY_RERANK_MAX_CANDIDATES` | No | `50` | Upper bound on documents sent to the reranker per search (`1..50`) | The reranker never sees the corpus |
| `IBEX_MEMORY_RERANK_CLIENT_BATCH_SIZE` | No | `32` | Documents per `POST /rerank` request (`1..64`); larger windows are split into concurrent requests | Must not exceed the TEI server's `--max-client-batch-size` (default `32`). Above it, a search whose window holds more documents than the server limit gets `413` and degrades to the fused order; windows at or below the limit still succeed. Startup warns when the largest possible request would exceed `32` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | (none) | OTLP/HTTP collector endpoint (e.g. `http://collector:4318/v1/traces`); empty disables span export while keeping context propagation. `https://c.example?tenant=memory` becomes `https://c.example/v1/traces?tenant=memory`; a non-`http(s)` scheme disables export | Alias: `IBEX_OTEL_EXPORTER_OTLP_ENDPOINT`. Transport follows the scheme: `https://` is TLS and `http://` is cleartext, matching the worker and the Go gRPC exporter (ADR-0019, §14) |
| `OTEL_SAMPLE_RATIO` | No | `0.01` | Root span sampling ratio (`0.0..1.0`) via `ParentBased(TraceIdRatioBased)`; invalid or out-of-range values fall back to `0.01` | Subordinate spans continue the parent sampling decision |
| `OTEL_SERVICE_NAME` | No | `IBEX_SERVICE_NAME`, then `ibex-memory` | `service.name` resource attribute | ADR-0019 §2 fallback chain |
| `OTEL_SERVICE_VERSION` | No | `dev` | `service.version` resource attribute | |
| `OTEL_DEPLOYMENT_ENVIRONMENT` | No | `IBEX_ENV`, `IBEX_MEMORY_ENV`, then `development` | `deployment.environment` resource attribute | |
| `OTEL_TRACES_SAMPLER` | No | (not read) | **Not consulted**; the memory service passes an explicit sampler | `OTEL_SAMPLE_RATIO` is authoritative; setting this logs one warning at startup |
| `OTEL_EXPORTER_OTLP_HEADERS` | No | (none) | Collector auth headers as comma-separated `key=value` pairs; the value must be URL-encoded (`Authorization=Bearer%20<token>`) | Put collector credentials here, not in the endpoint URL. The exporter logs the request URL when a flush fails; the service redacts the query string and userinfo from those records, but header auth is the supported path |

### Worker service (Celery — m3.5.A.1+)

Used by: **`services/worker/`** — see [services/worker/README.md](../services/worker/README.md).
Canonical settings use `IBEX_WORKER_*`. Legacy `CELERY_*` names in §13 are **not read** by the
worker unless explicitly aliased in a future milestone.

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_WORKER_BROKER_URL` | Conditional | derived | Full Celery broker URL | Broker-only override |
| `IBEX_WORKER_RESULT_BACKEND` | Conditional | derived | Full Celery result-backend URL | Result-only override |
| `IBEX_EXTRACTION_REDIS_URL` | No | falls back to `REDIS_URL` | Shared Redis base for **both** derived broker and result URLs | Not broker-only |
| `IBEX_WORKER_REDIS_URL` | No | falls back to `REDIS_URL` | Alias of shared Redis base | Same derivation as `REDIS_URL` |
| `IBEX_WORKER_MAINTENANCE_BEAT_SECONDS` | No | `300` | Beat interval for scheduled maintenance and billing sweeps | Tunable in tests |
| `IBEX_WORKER_FAILED_TASKS_SCRUB_DAYS` | No | `7` | Age at which `failed_tasks` payload columns (`args`, `kwargs`, `exception_message`, `traceback`) are overwritten with `[scrubbed]`/`[]`/`{}` (P1-21) | Row keeps its forensic shape; must be less than the retention window |
| `IBEX_WORKER_FAILED_TASKS_RETENTION_DAYS` | No | `30` | Age at which the `failed_tasks` row is deleted (P1-21) | |
| `IBEX_WORKER_IDEMPOTENCY_LEDGER_RETENTION_HOURS` | No | `24` | Age after finalize at which an `idempotency_ledger` row is deleted (P2-12) | Only `state='finalized'` rows are removed; a live claim is never pruned |
| `IBEX_WORKER_IDEMPOTENCY_TERMINAL_RETENTION_HOURS` | No | `720` | Age after terminal failure at which a `failed_terminal` `idempotency_ledger` row is deleted (ADR-0104) | Only `state='failed_terminal'` rows are removed; an active legal hold defers deletion until cleared |
| `IBEX_WORKER_USAGE_FACTS_RETENTION_MONTHS` | No | `13` | Whole calendar months of `ibex.usage_facts` and `ibex.usage_fact_events` kept before each month partition is dropped (P2-15, ADR-0101) | Needs `CLICKHOUSE_DSN`; the Postgres windows run without it, and this window runs without PostgreSQL |
| `IBEX_WORKER_RESULT_EXPIRES_SECONDS` | No | `3600` | Result TTL when `ignore_result=False` | Global default ignores results |
| `IBEX_WORKER_WORKER_CONCURRENCY` | No | `4` | Worker concurrency | Compose/Makefile may override |
| `IBEX_WORKER_WORKER_HOSTNAME` | No | `ibex-worker@%h` | Celery nodename for inspect/health | `%h` = hostname |
| `IBEX_WORKER_BEAT_SCHEDULE_FILE` | No | `/var/lib/ibex/celerybeat/celerybeat-schedule` | Beat persistence path | Writable in container image |
| `IBEX_WORKER_DATABASE_URL` | Conditional | (none) | Postgres DSN for dead-letter persistence | Alias: `POSTGRES_DSN` |
| `IBEX_WORKER_METRICS_PORT` | No | `8006` | Prometheus `/metrics` HTTP port | Memory service uses `8005` |
| `IBEX_WORKER_ENQUEUE_PORT` | No (**3.5.D.4**) | `8007` | Starlette port for `POST /internal/extraction/enqueue` and `GET /health` | Co-located with Celery worker (ADR-0072) |
| `IBEX_WORKER_ENQUEUE_HOST` | No (**3.5.D.4**) | `127.0.0.1` | Bind host for enqueue HTTP | Containers set `0.0.0.0` explicitly for probes |
| `IBEX_WORKER_ENQUEUE_API_TOKEN` | Yes* (**3.5.D.4**) | (none) | Static bearer for proxy→worker enqueue transport authentication only; the tenant authority is the signed `x-ibex-claim` verified with `IBEX_WORKER_ENQUEUE_CLAIM_KEY` | **No non-empty default.** Missing/blank → enqueue HTTP server does not start (fail-closed enablement). `POST /internal/extraction/enqueue` compares the bearer with `hmac.compare_digest` (401 on mismatch), then verifies `x-ibex-claim` — v1, HMAC-SHA256, 60 s TTL with 5 s skew — and refuses a body naming a different org/agent/session (403) (`services/worker/app/enqueue_http.py`). Probe `GET /health` stays unauthenticated (liveness only; no secrets), matching embedder `/health`. Secret; never logged |
| `IBEX_WORKER_ENQUEUE_CLAIM_KEY` | Yes* (**3.5.D.4**) | (none) | Shared HMAC-SHA256 key the worker verifies `x-ibex-claim` with; must differ from the bearer `IBEX_WORKER_ENQUEUE_API_TOKEN` | **No non-empty default.** Missing/blank/equal-to-bearer fails closed: the enqueue HTTP server does not start (logs `worker_enqueue_http_disabled` with an env-var-only reason), `GET /ready` returns 503, and `POST /internal/extraction/enqueue` returns 403 `claim_invalid`. One active key; rotation has no grace period and old-key claims are rejected. Secret; never logged |
| `IBEX_WORKER_EXTRACTION_PROVIDER` | No | `openai` | Extraction LLM backend: `openai` or `vllm` | Alias: `EXTRACTION_PROVIDER`. Fail-closed at first extract if required secrets/URL missing |
| `OPENAI_API_KEY` | Conditional | (none) | Bearer token for hosted OpenAI extraction | Required when provider=`openai`. Alias: `IBEX_WORKER_OPENAI_API_KEY` |
| `IBEX_WORKER_EXTRACTION_OPENAI_MODEL` | No | `gpt-4o-mini` | OpenAI model id | |
| `IBEX_WORKER_EXTRACTION_VLLM_MODEL` | No | `Qwen2.5-14B-Instruct` | vLLM served model id | Use `Qwen2.5-7B-Instruct` if 14B VRAM is too large |
| `IBEX_WORKER_EXTRACTION_BASE_URL` | Conditional | (none) | vLLM OpenAI-compatible base URL | Required when provider=`vllm`. Aliases: `IBEX_WORKER_EXTRACTION_VLLM_BASE_URL`, `EXTRACTION_BASE_URL` |
| `IBEX_ORG_DELETION_DEPLOYED_STORES` | No | (none) | Stores the org-deletion task may purge; the profile sets `postgres,redis` so deletion can remove both projections | Required for `DELETE /v1/organizations/{org_id}` to run fully |
| `IBEX_WORKER_MEMORY_BASE_URL` | Conditional | (none) | Memory service origin for `POST /v1/memories` | Alias: `MEMORY_BASE_URL` |
| `IBEX_WORKER_MEMORY_API_TOKEN` | Conditional (`env` mode) | (none) | Bearer token with `memory:write`; used only in `env` credential mode when `IBEX_WORKER_MEMORY_CREDENTIALS` is empty or absent. Refused in `db` mode. A non-empty map is exact-key-only and ignores this legacy token (startup warns naming only the env vars) | Alias: `MEMORY_API_TOKEN`. Secret; never logged |
| `IBEX_WORKER_MEMORY_CREDENTIALS` | No | (empty) | Optional JSON list of exact per-org/per-agent memory tokens for `env` mode: `[{"org_id":"<uuid>","agent_id":"<uuid>","token":"ibex_pat_..."}]`. A non-empty map is exact-key-only: a lookup miss never falls back to `IBEX_WORKER_MEMORY_API_TOKEN`. Refused in `db` mode. A miss raises `MemoryCredentialUnavailable` before any HTTP request | **Secret.** Validated at startup (PAT shape, canonical UUIDs, no duplicate key/token, bounded size); errors never echo a token. See [ADR-0103](adr/0103-per-org-service-credentials.md) |
| `IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE` | No | `env` (v1 profile sets `db`) | Memory credential source: `env` (configured map or legacy token) or `db` (sealed rows resolved through `ibex_core.lookup_agent_memory_credential` with the `ibex_worker` capability login; ADR-0108). In `db` mode a non-empty map or legacy token is refused, `POSTGRES_DSN`/`IBEX_WORKER_DATABASE_URL` and `IBEX_MEMORY_CREDENTIAL_KEY` are required, and there is no env/legacy fallback or cross-task token cache. Any other value fails startup | Not a secret |
| `IBEX_MEMORY_CREDENTIAL_KEY` / `IBEX_MEMORY_CREDENTIAL_KEY_ID` | Conditional (`db` mode; v1 profile: Yes) | (empty) / `v1` | Same dedicated per-agent memory credential sealing key and key-id as bootstrap/context (see §10). Required in `db` mode; a row whose key id differs fails lookup | **Secret** key; never logged. Required in `db` mode |
| `IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS` | No | `250` | Per-lookup wall clock (ms) for the worker DB credential resolver (pool checkout + query + decrypt); finite and `> 0`. Accepts a plain number or `ms`/`s` suffix | Not a secret |
| `IBEX_WORKER_SERVED_SCOPES` | No | (unset; in `env` mode defaults to the exact keys of a non-empty `IBEX_WORKER_MEMORY_CREDENTIALS` or unrestricted legacy mode when that map is empty; in `db` mode unset is unrestricted over active DB rows) | Optional JSON list of exact per-org/per-agent served scopes: `[{"org_id":"<uuid>","agent_id":"<uuid>"}]` (canonical lowercase UUIDs, max 256, no duplicate pairs; an explicit `[]` is refused). The extraction task resolves the scope at writer construction and `token_for` rejects an out-of-scope pair with the same `MemoryCredentialUnavailable` as a missing credential before credential lookup, provider work, or HTTP. Startup refuses any `env`-mode map key outside an explicit scope. In `db` mode this is an app-level selection policy, not a confidentiality boundary | Not a secret; validated at startup without echoing raw input; errors name only the env var/index/field |
| `CLICKHOUSE_DSN` | No | (none) | HTTP DSN for `ibex.llm_traces` | Empty → skip insert (fail-open) + metric. Alias: `IBEX_WORKER_CLICKHOUSE_DSN` |
| `POSTGRES_DSN` | Conditional | (none) | Alias for worker dead-letter DSN | Required when dead-letter persistence enabled |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | (none) | OTLP gRPC collector endpoint | Same scheme semantics as Go services (ADR-0019): `https://host:4317` exports over TLS (system root CAs, or `OTEL_EXPORTER_OTLP_CERTIFICATE`), while `http://host:4317` and a schemeless `host:4317` export cleartext. `insecure=True` is passed but the exporter overrides it for an `https` endpoint (P1-16, §14) |
| `OTEL_EXPORTER_OTLP_HEADERS` | No | (none) | Collector auth headers as gRPC metadata (`Authorization=Bearer%20<token>`) | A credential: sent with every export, readable on the wire whenever the endpoint is not `https://`. See §14 |
| `OTEL_SAMPLE_RATIO` | No | `0.01` | Trace sampling ratio (0–1) | Worker reads directly (no `IBEX_WORKER_` prefix) |
| `OTEL_SERVICE_NAME` | No | `ibex-worker` | OTel resource `service.name` | Fallback when unset |
| `REDIS_URL` | No | `redis://127.0.0.1:6379/0` | Shared Redis base when worker URL unset | Dev default in `Settings` |
| `REDIS_DB_QUEUE` | No | `1` | Broker logical DB (see §6) | Celery list keys |
| `REDIS_DB_RESULTS` | No | `3` | Result backend logical DB (see §6) | `celery-task-meta-*` keys |

Production (`IBEX_ENV=production`): require `IBEX_WORKER_BROKER_URL` or one of
`REDIS_URL` / `IBEX_EXTRACTION_REDIS_URL` / `IBEX_WORKER_REDIS_URL` in the environment.

### Context assembly knobs (Phase 3.5+)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_ENV` | Yes | (none; required explicitly) | Context runtime profile: `development`, `staging`, or `production`. Missing, empty, or unknown values fail startup. Staging/production require a policy public key set and `IBEX_CONTEXT_POLICY_MIN_EPOCH >= 1`, and every `AssembleContext` call requires a valid signed `policy_snapshot`. Development with keys verifies them; development without keys preserves the explicit legacy unsigned compatibility path |
| `IBEX_CONTEXT_TIMEOUT` | No | `45ms` | Outer retrieval deadline (also in §9); shared by context library |
| `IBEX_CONTEXT_DIRECTIVE_TIMEOUT_MS` | No | `5` | Directive Redis GET branch budget |
| `IBEX_CONTEXT_HOT_TIMEOUT_MS` | No | `15` | Hot-memory HTTP branch budget |
| `IBEX_CONTEXT_COLD_TIMEOUT_MS` | No | `45` | Cold search HTTP branch budget (embeds server-side) |
| `IBEX_CONTEXT_PACKER_DP_CELL_CEILING` | No | `437570` | DP→greedy fallback when `n×(buckets+1)` exceeds ceiling ([ADR-0069](../engineering/adr/0069-context-packer-dp-knapsack.md)) |
| `IBEX_CONTEXT_PACKER_MAX_CONSECUTIVE_SKIPS` | No | `5` | Greedy consecutive-skip stop (also in §9) |
| `IBEX_CONTEXT_FORMATTER_NONCE_BYTES` | No | `16` | `secrets.token_urlsafe` nbytes for **per-assembly** memory delimiter nonce (1..64; [ADR-0070](../engineering/adr/0070-context-formatter-ordering-nonce.md)) |
| `IBEX_CONTEXT_MEMORY_BASE_URL` | Conditional | (none) | Memory service base URL for hot/cold HTTP |
| `IBEX_CONTEXT_MEMORY_API_TOKEN` | Conditional (`env` mode) | (none) | Bearer token with `memory:read` bound to one org; used only in `env` credential mode when `IBEX_CONTEXT_MEMORY_CREDENTIALS` is empty or absent. Refused in `db` mode. Context also sends `X-Ibex-Org-Id` for the org it is assembling for; memory refuses a mismatch with 403 `ORG_MISMATCH` before any read and a non-UUID value with 400 (`services/context/app/clients/memory.py`:30; `services/memory/app/deps.py`:112-147`). An absent header keeps the token's org | Secret; never logged. Legacy single-org compatibility only; ignored when the credential map is non-empty |
| `IBEX_CONTEXT_MEMORY_CREDENTIALS` | No | (empty) | Optional JSON list of exact per-org/per-agent memory credentials for `env` mode: `[{"org_id":"<uuid>","agent_id":"<uuid>","token":"ibex_pat_..."}]`. A non-empty map is exact-key-only: a missing key never falls back to `IBEX_CONTEXT_MEMORY_API_TOKEN` and fails locally with branch detail `memory_credential_unavailable` before any HTTP call. Refused in `db` mode | **Secret.** Validated at startup (PAT shape, canonical UUIDs, no duplicate key/token, bounded size); errors never echo a token. Context also refuses a value equal to `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`. See [ADR-0103](adr/0103-per-org-service-credentials.md) |
| `IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE` | No | `env` (v1 profile sets `db`) | Memory credential source: `env` (map or legacy token) or `db` (sealed rows resolved through `ibex_core.lookup_agent_memory_credential` with the `ibex_context` capability login; ADR-0108). In `db` mode a non-empty map or legacy token is refused, `IBEX_CONTEXT_DATABASE_URL` and `IBEX_MEMORY_CREDENTIAL_KEY` are required, the login is asserted at startup, and there is no env/legacy fallback. Any other value fails startup | Not a secret |
| `IBEX_CONTEXT_DATABASE_URL` | Conditional (`db` mode) | (none) | PostgreSQL URL for the `ibex_context` capability login, used only in `db` credential mode; the pool is started at process startup and closed on shutdown | **Secret**; never logged. The login has no table grants, only EXECUTE on `lookup_agent_memory_credential` |
| `IBEX_MEMORY_CREDENTIAL_KEY` / `IBEX_MEMORY_CREDENTIAL_KEY_ID` | Conditional (`db` mode; v1 profile: Yes) | (empty) / `v1` | Same dedicated per-agent memory credential sealing key and key-id as bootstrap/worker (see §10). Required in `db` mode; a row whose key id differs fails lookup | **Secret** key; never logged. Required in `db` mode |
| `IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS` | No | `250` | Per-lookup wall clock (ms) for the context DB credential resolver (pool checkout + query + decrypt); finite and `> 0`. Accepts a plain number or `ms`/`s` suffix | Not a secret |
| `IBEX_CONTEXT_SERVED_SCOPES` | No | (unset; in `env` mode defaults to the exact keys of a non-empty `IBEX_CONTEXT_MEMORY_CREDENTIALS` or unrestricted legacy mode when that map is empty; in `db` mode unset is unrestricted over active DB rows) | Optional JSON list of exact per-org/per-agent served scopes: `[{"org_id":"<uuid>","agent_id":"<uuid>"}]` (canonical lowercase UUIDs, max 256, no duplicate pairs; an explicit `[]` is refused). Before credential lookup or any HTTP call, a requested pair outside the scope fails with the same `MemoryCredentialUnavailable`/`memory_credential_unavailable` outcome as a missing credential (no scope listing, no existence oracle). Startup refuses any `env`-mode map key outside an explicit scope. In `db` mode this is an app-level selection policy, not a confidentiality boundary | Not a secret; validated at startup without echoing raw input; errors name only the env var/index/field |
| `IBEX_CONTEXT_REDIS_URL` / `REDIS_URL` | Conditional | (none) | Redis for directive cache envelope |
| `IBEX_CONTEXT_DEADLINE_MS` | No | `40` | Server-side retrieval wall for AssembleContext; effective wait `min(IBEX_CONTEXT_TIMEOUT, deadline)` ([ADR-0071](../engineering/adr/0071-context-grpc-degradation-deadline.md)) |
| `IBEX_CONTEXT_GRPC_ADDR` | No | `127.0.0.1:9092` | ContextAssemblyService bind address (`python -m app`); must be a loopback IP literal (`127.0.0.1` or `::1`) — hostnames are rejected rather than resolved — or the server refuses to start ([ADR-0096](adr/0096-context-grpc-caller-authentication.md)) |
| `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` | Yes | (none) | Shared caller token compared against the `x-ibex-context-service-token` metadata entry on every RPC; 32–512 characters of `[A-Za-z0-9_-]`. Secret; never logged. The server refuses to start without it and refuses a value equal to `IBEX_CONTEXT_MEMORY_API_TOKEN` or any token in `IBEX_CONTEXT_MEMORY_CREDENTIALS` |
| `IBEX_CONTEXT_POLICY_PUBLIC_KEYS` | Staging/production yes (GAP-002); optional in development | (empty) | JSON object mapping policy-signing key ids to PEM RSA public keys from AuthService (`IBEX_AUTH_POLICY_SIGNING_KEY_PEM`), the same generated set the proxy uses (`policy_public_keys.json`); wins over `_FILE`. Context verifies the forwarded `AssembleContextRequest.policy_snapshot` envelope and binds org/agent/snapshot id/digest/permissions to the signed claims while binding a user `principal_id` to the signed subject, or a service `token_id` to the signed subject and `principal_id` to the signed agent (those caller-declared fields remain unsigned) (ADR-0102). Staging/production startup fails closed without keys; development without keys keeps the legacy unsigned path |
| `IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE` | No | (empty) | Path to the JSON policy key set, used when `IBEX_CONTEXT_POLICY_PUBLIC_KEYS` is empty. Inline JSON wins; a set-but-unreadable, empty, or invalid file fails startup. The v1 profile mounts `/run/secrets/policy_public_keys.json` here |
| `IBEX_CONTEXT_POLICY_MIN_EPOCH` | No | `0` | Minimum accepted policy-snapshot epoch; snapshots below it fail closed. Staging/production require an explicit floor `>= 1` at startup. Raise with `IBEX_AUTH_POLICY_EPOCH` and `IBEX_PROXY_POLICY_MIN_EPOCH` when rotating policy authority |
| `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS` | No | (empty) | Comma-separated policy-signing key ids rejected before key lookup even if still present in the key set; entries trimmed, empty fields ignored, duplicates removed; requires policy keys configured. Read at context startup only; changing it requires recreating the context container with the new environment in addition to the proxy when revoking globally. No live key-revocation propagation claimed |
| `IBEX_CONTEXT_P95_TARGET_MS` | No | `50` | Target p95 | Alerting/benchmarks |
| `IBEX_CONTEXT_MAX_MEMORIES` | No | `20` | Memories injected per assembly when the request sets no `max_memories`; a request cap (1–100) wins, `0` disables the server cap (unlimited) |
| `IBEX_CONTEXT_RESPONSE_RESERVE_RATIO` | No | `0.15` | Reserve for model output |

`IBEX_CONTEXT_SAFETY_BUFFER_RATIO` is not configurable: the safety buffer is a per-tokenizer-family value in the capability catalog (`services/context/app/data/model_capabilities.v1.json`), applied at `services/context/app/budget.py`; an env override would be a second source of truth.

Proxy client switches for assembly live in §9 (`IBEX_CONTEXT_ENABLED`, `IBEX_CONTEXT_GRPC_TARGET`, `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`, `IBEX_CONTEXT_ASSEMBLE_TIMEOUT`, …).

Caller authentication here is a shared-secret check on the hop, not per-user identity. `principal_context` must be present and its `org_id`/`agent_id` must equal the request selectors, the directive key and memory hits are derived from that principal, and the bind is loopback-only. Protected profiles (`staging`/`production`) additionally require the proxy-forwarded AuthService-signed `policy-snapshot.v1` envelope (`IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE`, `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`, `IBEX_CONTEXT_POLICY_MIN_EPOCH >= 1`) and bind org/agent, snapshot id/digest, and permissions to the signed claims and bind a user `principal_id` to the signed subject, or a service `token_id` to the signed subject and `principal_id` to the signed agent (those caller-declared fields remain unsigned) before retrieval (ADR-0102); development without keys keeps the explicit legacy unsigned compatibility path. Even with the signed binding there is no TLS, no per-user token validation, no live revocation, and a valid snapshot can be replayed within its freshness window. A shared token holder in an unconfigured development process can still assert any principal. Tenant isolation remains a proxy-side property, and the owner D6 decision, completion-matrix/ledger promotion, and S08 guard limits remain separate ([ADR-0096](adr/0096-context-grpc-caller-authentication.md), [ADR-0102](adr/0102-principal-context-policy-snapshot-binding.md)).

### Ranking weights (defaults)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_RANK_WEIGHT_RELEVANCE` | No | `0.40` | Cosine similarity weight |
| `IBEX_RANK_WEIGHT_RECENCY` | No | `0.25` | Recency weight (category-conditional half-lives in Phase 3) |
| `IBEX_RANK_WEIGHT_USEFULNESS` | No | `0.20` | Usefulness / feedback weight |
| `IBEX_RANK_WEIGHT_CONFIDENCE` | No | `0.10` | Confidence weight |
| `IBEX_RANK_WEIGHT_FREQUENCY` | No | `0.05` | Access frequency weight |
| `IBEX_COMPOSITE_RELEVANCE_FLOOR` | No | `0.15` | Scoring-time floor on the composite relevance component; candidates below are excluded before `composite_score` ([ADR-0068](../engineering/adr/0068-composite-relevance-gate.md)). Distinct from retrieval `min_similarity` ([ADR-0053](../engineering/adr/0053-vector-store-abstraction.md)). Alias: `IBEX_MEMORY_COMPOSITE_RELEVANCE_FLOOR`. Must be &lt; `0.5` (settings); values &gt; `0.5` would exclude FTS hits. |

**Rule:** weights must sum to 1.0; validate at startup.

---

## 11b) MCP Memory Server Variables (2.5.G6.M1+)

Used by: **`services/mcp-memory/`** — see [MCP_SERVER.md](MCP_SERVER.md) and [ADR-0050](../engineering/adr/0050-mcp-server-skeleton.md).

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_ENV` | No | `development` | Environment name: `development`, `staging`, or `production`; unknown values are rejected at startup | `development` is refused for HTTP on a non-loopback `IBEX_MCP_HOST`; `production` forbids stdio |
| `IBEX_MCP_TRANSPORT` | No | `streamable_http` | `streamable_http` \| `stdio` | `stdio` is dev-only |
| `IBEX_MCP_ALLOW_STDIO` | No | `false` | Explicit stdio gate | Required with `stdio` |
| `IBEX_MCP_HOST` | No | `127.0.0.1` | HTTP bind host | Non-loopback bind refuses `development`; containers set `0.0.0.0` only with `staging` or `production` |
| `IBEX_MCP_PORT` | No | `8090` | HTTP listen port | |
| `IBEX_MCP_MAX_REQUEST_BODY_BYTES` | No | `131072` | Whole HTTP request body cap for `/mcp` (128 KiB), enforced before parsing by the shared ASGI `BodyLimitMiddleware`; applies to all HTTP routes including probes | On protected `/mcp`, oversized authenticated request → `413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with standard envelope and one `X-Request-ID`; unauthenticated oversized `/mcp` request still returns `401` because BearerAuth stays outer there; probe routes (`/health`, `/ready`, `/metrics`, discovery) are not bearer-protected and receive the body cap; chunked bodies counted; invalid/negative/conflicting `Content-Length` → `400 VALIDATION_ERROR` (`"Invalid Content-Length header"`). 34,830 bytes headroom over worst-case `write_memory` (~96,242 escaped bytes) |
| `IBEX_MCP_DOCS_BASE_URL` | No | `https://docs.ibexharness.com` | Base URL for error `docs_url` links | Shared body-limit `413` uses `{base}/errors/PAYLOAD_TOO_LARGE` when set |
| `IBEX_MCP_RESOURCE_URL` | No | `http://127.0.0.1:8090/mcp` | Public MCP resource URL | Used in auth challenge metadata; production requires non-loopback HTTPS |
| `IBEX_MCP_AUTH_SERVER_URL` | No | `http://127.0.0.1:8080` | AS URL advertised in protected-resource metadata | Discovery hook only; production requires non-loopback HTTPS |
| `IBEX_MCP_ALLOWED_HOSTS` | No | (empty) | Comma-separated exact Host allow-list for DNS-rebinding protection (`host`, `host:port`, or wildcard port `host:*`); alias `IBEX_MCP_ALLOWED_HOSTS_CSV` | Outside development, an empty list rejects `/mcp` with 421 (fail closed; no default host — service optional/default-off and not launched by the supported `v1-single-node` profile). Bearer auth runs before transport validation. For POST requests the SDK first requires `Content-Type: application/json` (missing or invalid returns 400); Host 421 and Origin 403 checks apply only after it passes, and GET/non-POST requests have no Content-Type precheck. Development disables DNS-rebinding protection entirely, so allow-lists are not enforced there (the separate loopback bind rule still applies). Only the raw `Host` header is checked; `X-Forwarded-Host` is not trusted |
| `IBEX_MCP_ALLOWED_ORIGINS` | No | (empty) | Comma-separated Origin allow-list for DNS-rebinding protection; alias `IBEX_MCP_ALLOWED_ORIGINS_CSV` | When DNS-rebinding protection is enabled, requests with no `Origin` header or an empty `Origin` value pass the Origin check; any nonempty `Origin` must match an entry, and an empty list rejects a nonempty/unlisted Origin with 403. Raw request header only; forwarded headers are not trusted |
| `IBEX_AUTH_GRPC_ADDR` | Yes (HTTP mode) | `127.0.0.1:9091` | Auth `ValidateToken` target | TLS 1.2+ outside development with the required CA; development may use plaintext only for loopback/private IP or mesh short name (e.g. `auth`) |
| `IBEX_AUTH_GRPC_CA_FILE` | Outside development | (empty) | PEM CA bundle used to verify the AuthService gRPC certificate | Required outside development; the MCP memory Auth channel uses TLS 1.2+ with that CA. Development may omit it for the trust-gated plaintext path |
| `IBEX_MCP_AUTH_TIMEOUT_MS` | No | `50` | Per-call auth deadline | Fail closed on timeout |
| `IBEX_MCP_CLICKHOUSE_URL` | No | (empty) | ClickHouse HTTP base for audit inserts (include credentials when required, e.g. `http://<user>:<password>@127.0.0.1:8123`; compose-dev fixture uses `CLICKHOUSE_PASSWORD` from `infra/compose/dev/.env`) | Empty → logging sink |
| `IBEX_MCP_AUDIT_QUEUE_SIZE` | No | `1024` | Async audit queue depth | Drops + metric when full |
| `IBEX_MCP_REDIS_URL` | No | (empty) | Redis URL for org MCP RPM limiter | Empty → Noop (allow all). Alias `REDIS_URL`. Fail-open on Redis errors |
| `IBEX_MCP_RATE_LIMIT_RPM` | No | `120` | Independent org-wide MCP tool budget (calendar-minute) | Enforced when Redis URL set; key `ratelimit:{org_id}:mcp:{unix_minute}` |
| `IBEX_MCP_RATE_LIMIT_ORG_OVERRIDES` | No | (empty) | `uuid=rpm,uuid2=rpm2` per-org MCP RPM overrides | Same parse shape as `IBEX_RATE_LIMIT_ORG_OVERRIDES` |
| `IBEX_MEMORY_HTTP_URL` | Yes for 3.5.E.2 tools | (none) | Memory service base URL for `search_memory` / `write_memory` (`POST /v1/memories/search`, `POST /v1/memories`); alias `IBEX_MCP_MEMORY_HTTP_URL` | Empty → tool calls fail closed |
| `IBEX_MCP_MEMORY_TIMEOUT_MS` | No | `5000` | Per-call timeout for memory HTTP from mcp-memory | Fail closed on timeout |

### MCP Operator Gateway Variables (GAP-009)

Used by: **`services/mcp-operator/`** — read-only MCP operator gateway (default off; see [ADR-0086](../engineering/adr/0086-mcp-operator-gateway.md)).

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_ENV` | No | `development` | Environment name: `development`, `staging`, or `production`; alias `IBEX_MCP_OPERATOR_ENV`; blank treated as unset; unknown values fail startup | `development` is refused on a non-loopback `IBEX_MCP_OPERATOR_HOST` even while disabled; an unset value logs a relaxed-posture warning |
| `IBEX_MCP_OPERATOR_ENABLED` | No | `false` | Enables the MCP surface; disabled serves only `/health`, `/ready`, `/metrics` | Dependencies are not required while disabled |
| `IBEX_MCP_OPERATOR_HOST` / `IBEX_MCP_OPERATOR_PORT` | No | `127.0.0.1` / `8091` | Bind settings | Image defaults host to `0.0.0.0`; a non-loopback bind requires a protected `IBEX_ENV` |
| `IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES` | No | `16384` | Whole HTTP request body cap for `/mcp` (16 KiB) when `IBEX_MCP_OPERATOR_ENABLED=true`, enforced before parsing by the shared ASGI `BodyLimitMiddleware`; disabled serves probes/metrics only with no body cap | When enabled, on protected `/mcp` oversized authenticated request → `413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with standard envelope and one `X-Request-ID`; unauthenticated oversized `/mcp` request still returns `401` because BearerAuth stays outer there; probe routes (`/health`, `/ready`, `/metrics`) are not bearer-protected and receive the body cap when enabled; chunked bodies counted; ~4× headroom over worst-case `evidence.query` (~4,099 escaped bytes) |
| `IBEX_MCP_OPERATOR_DOCS_BASE_URL` | No | `https://docs.ibexharness.com` | Base URL for error `docs_url` links | Shared body-limit `413` uses `{base}/errors/PAYLOAD_TOO_LARGE` when set |
| `IBEX_MCP_OPERATOR_RESOURCE_URL` | No | `http://127.0.0.1:8091/mcp` | Advertised MCP resource URL | Public HTTPS in production |
| `IBEX_MCP_OPERATOR_AUTH_SERVER_URL` | No | `http://127.0.0.1:8080` | Advertised authorization-server URL | Public HTTPS in production |
| `IBEX_AUTH_GRPC_ADDR` / `IBEX_MCP_OPERATOR_AUTH_GRPC_ADDR` | When enabled | `127.0.0.1:9091` | Auth `ValidateToken` target | TLS 1.2+ outside development with the required CA |
| `IBEX_AUTH_GRPC_CA_FILE` | Outside development when enabled | (empty) | PEM CA bundle used to verify the AuthService gRPC certificate | Required outside development (ADR-0097 §4) |
| `IBEX_MCP_OPERATOR_AUTH_TIMEOUT_MS` | No | `50` | Per-call auth deadline | Fail closed on timeout |
| `IBEX_MCP_OPERATOR_DATABASE_URL` / `IBEX_DATABASE_URL` | When enabled | (empty) | Tenant-scoped read database DSN | Reads run with `app.current_org_id` bound (RLS) |
| `IBEX_MCP_OPERATOR_REDIS_URL` / `REDIS_URL` | Protected profiles when enabled | (empty) | Redis for org rate limiting | Empty in development disables limiting (Noop) |
| `IBEX_MCP_OPERATOR_RATE_LIMIT_RPM` | No | `120` | Org-wide requests per minute | |
| `IBEX_MCP_OPERATOR_RATE_LIMIT_ORG_OVERRIDES` | No | (empty) | `uuid=rpm,uuid2=rpm2` per-org overrides | Same parse shape as `IBEX_RATE_LIMIT_ORG_OVERRIDES` |
| `IBEX_MCP_ALLOWED_HOSTS` / `IBEX_MCP_OPERATOR_ALLOWED_HOSTS` | No | (empty) | Comma-separated extra Host values for DNS-rebinding protection | |
| `IBEX_MCP_ALLOWED_ORIGINS` / `IBEX_MCP_OPERATOR_ALLOWED_ORIGINS` | No | (empty) | Comma-separated Origin values for DNS-rebinding protection | |
| `IBEX_MCP_OPERATOR_CLICKHOUSE_URL` | No | (empty) | ClickHouse HTTP base for metadata-only audit inserts | Empty → logging sink only |
| `IBEX_MCP_OPERATOR_AUDIT_QUEUE_SIZE` | No | `1024` | Async audit queue depth | Drops + metric when full |
| `IBEX_OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_EXPORTER_OTLP_ENDPOINT` | No | (empty) | Optional OTLP tracing export endpoint | |

---

## 11c) MCP Operator Gateway Variables (GAP-009)

Used by: **`services/mcp-operator/`** — see [MCP operator gateway](/docs/mcp/operator-gateway) and [ADR-0086](adr/0086-mcp-operator-gateway.md). Default-off; not launched by the `v1-single-node` profile.

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `IBEX_ENV` | No | `development` | Environment name: `development`, `staging`, or `production`; unknown values fail startup | `development` is refused for HTTP on a non-loopback `IBEX_MCP_OPERATOR_HOST`, even while default-off |
| `IBEX_MCP_OPERATOR_ENABLED` | No | `false` | Enables the MCP surface | While false, only probes and metrics are served |
| `IBEX_MCP_OPERATOR_HOST` | No | `127.0.0.1` | HTTP bind host | Container image defaults `0.0.0.0` and requires a protected `IBEX_ENV` |
| `IBEX_MCP_OPERATOR_PORT` | No | `8091` | HTTP listen port | Streamable HTTP only |
| `IBEX_MCP_OPERATOR_RESOURCE_URL` | No | `http://127.0.0.1:8091/mcp` | Advertised MCP resource URL | Production requires public HTTPS |
| `IBEX_MCP_OPERATOR_AUTH_SERVER_URL` | No | `http://127.0.0.1:8080` | Advertised authorization server URL | Production requires public HTTPS |
| `IBEX_AUTH_GRPC_ADDR` | Yes when enabled | `127.0.0.1:9091` | AuthService gRPC target | Used for `ValidateToken` and `IssuePolicySnapshot` |
| `IBEX_AUTH_GRPC_CA_FILE` | Outside development when enabled | (empty) | PEM CA bundle for AuthService gRPC TLS | Development may omit it for the trust-gated plaintext path |
| `IBEX_MCP_OPERATOR_AUTH_TIMEOUT_MS` | No | `50` | Per-call AuthService deadline | Fail closed on timeout |
| `IBEX_MCP_OPERATOR_DATABASE_URL` | Yes when enabled | (empty) | Tenant-scoped read database | Alias `IBEX_DATABASE_URL`; runs as `ibex_app` with `app.current_org_id` |
| `IBEX_MCP_OPERATOR_REDIS_URL` | Protected profiles when enabled | (empty) | Org rate-limit store | Alias `REDIS_URL`; fail closed on outage in protected profiles |
| `IBEX_MCP_OPERATOR_RATE_LIMIT_RPM` | No | `120` | Org-wide requests per minute | Calendar-minute budget |
| `IBEX_MCP_OPERATOR_RATE_LIMIT_ORG_OVERRIDES` | No | (empty) | `uuid=rpm,uuid2=rpm2` overrides | Validated at startup |
| `IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS` | Protected profiles when enabled | (empty; development bitmap fallback) | JSON object mapping policy-signing key ids to PEM RSA public keys from AuthService (`IBEX_AUTH_POLICY_SIGNING_KEY_PEM`) | Keys required in `staging`/`production`; verified against `policy-snapshot.v1`; RSA >=2048 public keys with unique trimmed key ids and no duplicate JSON properties; never contains private keys |
| `IBEX_MCP_OPERATOR_POLICY_REVOKED_KEY_IDS` | No | (empty) | Comma-separated policy key ids rejected even while present in the key set | Requires `IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS`; blank entries ignored |
| `IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH` | No | `0` | Minimum accepted snapshot epoch | Must be non-negative; positive value requires `IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS`; `0` accepts any structurally valid epoch |
| `IBEX_MCP_OPERATOR_CLICKHOUSE_URL` | No | (empty) | ClickHouse HTTP endpoint for `ibex.mcp_tool_calls` audit rows | Empty → structured logs only; rich fields persisted when set (migration `000008`) |
| `IBEX_MCP_OPERATOR_AUDIT_QUEUE_SIZE` | No | `1024` | Async audit queue depth | Drops events when full |
| `IBEX_MCP_OPERATOR_ALLOWED_HOSTS` / `IBEX_MCP_OPERATOR_ALLOWED_ORIGINS` | No | (empty) | Extra DNS-rebinding allow-list values | Aliases `IBEX_MCP_ALLOWED_HOSTS` / `IBEX_MCP_ALLOWED_ORIGINS` |
| `IBEX_OTEL_EXPORTER_OTLP_ENDPOINT` | No | (empty) | OTLP HTTP tracing endpoint | Optional |

---

## 12) Session Management Variables

Used by: **api**, **proxy**, **workers**, **dashboard**

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_SESSION_HEARTBEAT_INTERVAL_SECONDS` | No | `10` | SDK heartbeat cadence |
| `IBEX_SESSION_HEARTBEAT_TTL_SECONDS` | No | `30` | Session considered dead after TTL |
| `IBEX_SESSION_SUSPEND_AFTER_SECONDS` | No | `30` | Transition to suspended after missed heartbeats |
| `IBEX_SESSION_CHECKPOINT_EVERY_N_CALLS` | No | `10` | Auto-checkpoint cadence |
| `IBEX_SESSION_CHECKPOINT_MAX_SIZE_BYTES` | No | `1048576` | 1MB max | Keep checkpoint lean |
| `IBEX_SESSION_RETENTION_DAYS` | No | `30` | Session metadata retention |
| `IBEX_SESSION_ARCHIVE_TO_S3_ENABLED` | No | `true` | Archive session transcripts |

### Loop detection

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_LOOP_WINDOW_SIZE` | No | `20` | Sliding window size |
| `IBEX_LOOP_SUSPECT_THRESHOLD` | No | `5` | Same semantic fingerprint occurrences |
| `IBEX_LOOP_STOP_THRESHOLD` | No | `10` | Hard stop threshold |
| `IBEX_LOOP_ACTION` | No | `suspend` | `warn` \| `suspend` |

---

## 13) Worker / Queue Variables (Celery)

Used by: **worker service** (preferred start: Phase **3.5** extraction; Phase **4.5** intelligence jobs)

**Shipped m3.5.A.1:** the worker reads **`IBEX_WORKER_*`** settings (§11 Worker service), not the
generic `CELERY_*` names below. Treat this table as legacy / cross-project reference until
aliases are added explicitly.

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `CELERY_BROKER_URL` | Legacy | (none) | **Not read by worker** — use `IBEX_WORKER_BROKER_URL` |
| `CELERY_RESULT_BACKEND` | Legacy | (same as broker) | **Not read by worker** — use `IBEX_WORKER_RESULT_BACKEND` |
| `CELERY_RESULT_EXPIRES` | No | `3600` | Result key TTL (seconds) | Avoid unbounded Redis growth |
| `CELERY_TASK_IGNORE_RESULT` | No | `true` | Default ignore-result for extraction | Opt in per task when visibility needed |
| `CELERY_CONCURRENCY` | No | `4` | Worker processes/threads | Tune per CPU |
| `CELERY_PREFETCH_MULTIPLIER` | No | `4` | Prefetch count | Controls fairness |
| `CELERY_MAX_TASKS_PER_CHILD` | No | `1000` | Restart child to avoid leaks | |
| `CELERY_TASK_ACKS_LATE` | No | `true` | Ack only after completion | At-least-once |
| `CELERY_TASK_TIME_LIMIT_SECONDS` | No | `300` | Hard time limit | Prevent stuck jobs |
| `CELERY_TASK_SOFT_TIME_LIMIT_SECONDS` | No | `240` | Soft limit | Graceful shutdown |
| `IBEX_CELERY_QUEUES` | Planned **3.5** | `extraction,embedding,maintenance,mcp_audit` | Queues this worker consumes | Exact names situational |

### Streams / job routing (illustrative — Celery Redis lists preferred for extraction enqueue)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_STREAM_MEMORY_EXTRACTION` | No | `memory_extraction_jobs` | Legacy/stream name if used |
| `IBEX_STREAM_CONFLICT_DETECTION` | No | `conflict_detection_jobs` | Stream name |
| `IBEX_STREAM_FINGERPRINT` | No | `fingerprint_jobs` | Phase **4.5** |
| `IBEX_STREAM_NOTIFICATIONS` | No | `notification_jobs` | Stream name |
| `IBEX_STREAM_DLQ_SUFFIX` | No | `:dlq` | Dead-letter suffix |

---

## 14) Observability Variables (OTel / Sentry)

Used by: **all services**

### OpenTelemetry

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OTEL_SERVICE_NAME` | Yes* | from `IBEX_SERVICE_NAME` | OTel service name |
| `OTEL_SERVICE_VERSION` | No | `dev` | Binary version tag |
| `OTEL_DEPLOYMENT_ENVIRONMENT` | No | from `IBEX_ENV` | `development`, `staging`, `production` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | (none) | OTLP gRPC collector as `host:port` (e.g. `127.0.0.1:4317`); empty = noop. Port is required in every supported form: `https://host:port[/path]` normalizes to `host:port` with TLS; `http://host:port[/path]` and schemeless `host:port` normalize to `host:port` and export cleartext. Missing host or port, invalid ports, URL userinfo, malformed URLs, and non-`http(s)` schemes (e.g. `ftp://`) return a `ConfigFromEnv` error instead of being stripped or passed through (ADR-0051 local LGTM: `make observability-up`) | **The scheme is authoritative.** `OTEL_EXPORTER_OTLP_INSECURE` / `OTEL_EXPORTER_OTLP_TRACES_INSECURE` cannot downgrade `https://` or upgrade `http://`/schemeless. `https://` verifies with system roots by default or the configured CA file; Go sets minimum TLS 1.2. See [Export transport and collector credentials](#export-transport-and-collector-credentials-p1-16) |
| `OTEL_EXPORTER_OTLP_HEADERS` | No | (none) | Collector auth headers sent as gRPC metadata on every export (`key=value` pairs, comma-separated, URL-encoded) | A credential, not a label: readable on the wire whenever the export is cleartext (`http://` or schemeless endpoints), and carried inside TLS for `https://` endpoints. See [Export transport and collector credentials](#export-transport-and-collector-credentials-p1-16) |
| `OTEL_EXPORTER_OTLP_INSECURE` | No | (not consulted for transport) | Accepted by the OTel environment reader but does not change IBEX's transport decision | Scheme is authoritative: `true` cannot downgrade an `https://` endpoint and `false` cannot upgrade an `http://` or schemeless endpoint |
| `OTEL_EXPORTER_OTLP_TRACES_INSECURE` | No | (not consulted for transport) | Trace-specific alias for `OTEL_EXPORTER_OTLP_INSECURE`; same scheme-authoritative behavior | Takes precedence over the generic variable only in the OTel reader; neither can override the endpoint scheme |
| `OTEL_EXPORTER_OTLP_CERTIFICATE` | No | system roots | Path to a PEM CA bundle used to verify the collector on `https://` endpoints | Unreadable, empty, or malformed files make `ConfigFromEnv` return an error (fail closed), even when the endpoint is cleartext or empty |
| `OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE` | No | falls back to `OTEL_EXPORTER_OTLP_CERTIFICATE` | Trace-specific CA bundle path; takes precedence over the generic variable when set | Same fail-closed validation; a trace-specific path that is invalid is an error even if the generic path is valid |
| `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE` | No | (none) | Path to a PEM client certificate for mTLS | Must be paired with `OTEL_EXPORTER_OTLP_CLIENT_KEY`; an incomplete pair, unreadable/empty/malformed file, or mismatched key returns a `ConfigFromEnv` error |
| `OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE` | No | falls back to `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE` | Trace-specific client certificate path; takes precedence over the generic variable when set | Same pairing and fail-closed rules |
| `OTEL_EXPORTER_OTLP_CLIENT_KEY` | No | (none) | Path to the PEM private key for `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE` | Must be paired with a client certificate; validated fail-closed |
| `OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY` | No | falls back to `OTEL_EXPORTER_OTLP_CLIENT_KEY` | Trace-specific client key path; takes precedence over the generic variable when set | Same pairing and fail-closed rules |
| `OTEL_SAMPLE_RATIO` | No | `0.01` | Fraction of root spans sampled (`ParentBased` + `TraceIDRatio`) |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | No | `grpc` | Reserved; Phase 1 uses gRPC only |
| `OTEL_PROPAGATORS` | No | `tracecontext,baggage` | Fixed in `packages/telemetry` (ADR-0019) |

\*Required directly or via `IBEX_SERVICE_NAME` fallback.

#### Export transport and collector credentials (P1-16)

The endpoint scheme is authoritative for every IBEX OTLP exporter, and the
scheme decides whether spans are encrypted on the wire.

**Is this traffic encrypted?** Yes for an `https://` endpoint; no for `http://`
or a schemeless `host:port` endpoint. For the Go services, set only the scheme:
`OTEL_EXPORTER_OTLP_INSECURE` / `OTEL_EXPORTER_OTLP_TRACES_INSECURE` do not
change the result in either direction.

- **Go (`packages/telemetry`): the endpoint scheme decides.**
  `parseOTLPEndpoint` (`packages/telemetry/env.go`) preserves the URL scheme
  instead of stripping it. Port is required in every supported form:
  `https://host:port[/path]` normalizes to
  `host:port` with `Config.OTLPTLS = true`, while `http://host:port[/path]` and
  schemeless `host:port` normalize to `host:port` with `OTLPTLS` false. Empty
  disables the exporter. Missing host/port, invalid ports, URL userinfo,
  malformed URLs, and non-`http(s)` schemes return an error from `ConfigFromEnv`
  instead of silently changing transport.
  For `https://`, `newTraceProvider` passes explicit
  `otlptracegrpc.WithTLSCredentials(credentials.NewTLS(...))`; verification uses
  the system roots by default, or `OTEL_EXPORTER_OTLP_CERTIFICATE` /
  `OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE` when configured (`TRACES_` wins per
  variable). Optional mTLS uses `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE` /
  `OTEL_EXPORTER_OTLP_CLIENT_KEY` (with the `TRACES_` variants taking
  precedence); both members of the pair are required. The Go client sets a
  minimum of TLS 1.2. For `http://` and schemeless endpoints, the exporter
  passes `WithInsecure()` plus an explicit insecure dial credential so it stays
  cleartext.
  The explicit options override `otlptracegrpc`'s own environment handling:
  environment-derived certificate credentials cannot upgrade an `http://` or
  schemeless endpoint to TLS, and `OTEL_EXPORTER_OTLP_INSECURE` /
  `OTEL_EXPORTER_OTLP_TRACES_INSECURE` (including `true` on `https://` or
  `false` on `http://`) cannot override the scheme in either direction.
  Certificate paths are validated while building config: a configured CA,
  client certificate, or client key that is unreadable, empty, malformed, or an
  incomplete/mismatched pair makes `ConfigFromEnv` return an error (fail closed)
  even if the endpoint is cleartext or unset, and the exporter fails closed if a
  file changes or becomes invalid before `Init`. The local transport tests in
  `packages/telemetry/exporter_transport_test.go` cover both cleartext and TLS
  collectors, including environment certificate variables on an `http://`
  endpoint and `INSECURE=true` on an `https://` endpoint.
- **The worker (`services/worker/app/telemetry.py`): the endpoint scheme decides.**
  It passes `insecure=True`, but the OTLP gRPC exporter overrides that flag when
  the scheme is `https` (`opentelemetry-exporter-otlp-proto-grpc` 1.45.2,
  `OTLPExporterMixin.__init__`: `if parsed_url.scheme == "https": insecure = False`).
  An `https://host:4317` worker endpoint opens a TLS channel verified against the
  system root CAs, or against `OTEL_EXPORTER_OTLP_CERTIFICATE` when that is set.
  Only `http://host:4317` and a schemeless `host:4317` export cleartext, and
  `OTEL_EXPORTER_OTLP_INSECURE` cannot change either case, because the worker
  passes `insecure` explicitly.
- **The memory service** uses the OTLP/HTTP exporter, which derives TLS from the
  endpoint scheme too: an `https://` endpoint there is encrypted, `http://` is
  not, and a non-`http(s)` scheme disables export rather than downgrading it.

**What leaves the process.** When the endpoint is set, every export carries the
span names and attributes the sending service records — for the Go services the
`{method} {route_template}` span name plus the HTTP method, status code, and
request id — along with the resource attributes `service.name`,
`service.version`, and `deployment.environment`. On a cleartext channel anyone on
the path can read and modify them; an `https://` channel protects them in transit.

**Collector credentials travel with them.** The gRPC exporters attach an
`OTEL_EXPORTER_OTLP_HEADERS` value — for example
`Authorization=Bearer%20<token>` — as gRPC metadata on every `Export` RPC. Over a
cleartext channel (`http://` or a schemeless endpoint), anyone on the path can
read that token and replay it against the collector. An `https://` endpoint
carries it inside TLS. The redaction the services apply to logs and to the
exporter's own failure records does not encrypt the wire, and it does not reach
the RPC metadata at all.

**Where it is a no-op.** The supported deployment profile, `v1-single-node`
(ADR-0097), sets no `OTEL_EXPORTER_OTLP_ENDPOINT`, so no exporter is built and
no span leaves the process. `infra/compose/test` leaves it unset too. Only
`infra/compose/dev` defaults it to `http://host.docker.internal:4317`, which is
a container-to-host hop on a developer machine.

**How to treat it.** Use an `https://` endpoint with collector certificates
trusted by the system roots or by the configured CA file whenever spans or
collector headers cross a network boundary. Treat `http://` and schemeless
endpoints as cleartext: they are appropriate only for loopback or a trusted
development network (for example `infra/compose/dev`'s
`http://host.docker.internal:4317` and local LGTM `make observability-up`).
Do not put `OTEL_EXPORTER_OTLP_HEADERS` credentials on a cleartext endpoint.
Setting `OTEL_EXPORTER_OTLP_INSECURE` or `OTEL_EXPORTER_OTLP_TRACES_INSECURE`
does not force TLS on a cleartext endpoint or downgrade an `https://` endpoint;
change the endpoint scheme and configure a trusted CA and client certificate
pair as needed.

**Sampling policy recommendation:**

- sample 1% of normal traffic
- sample 100% of errors and slow requests (implemented in app logic if needed)

### Sentry

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `SENTRY_DSN` | No | (none) | DSN for error reporting |
| `SENTRY_ENVIRONMENT` | No | from `IBEX_ENV` | Environment name |
| `SENTRY_RELEASE` | No | git sha | Release version |
| `SENTRY_TRACES_SAMPLE_RATE` | No | `0.01` | Trace sampling |
| `SENTRY_PROFILES_SAMPLE_RATE` | No | `0.00` | Profiles sampling (off by default) |

---

## 15) Operator session variables (4.P.0+)

Used by **`services/api`** for operator session cookies and JWTs. The Console reads them through the same-origin BFF. The `DASHBOARD_*` names are legacy API config keys and are kept for compatibility.

Topology and hostnames: [ADR-0078](adr/0078-operator-runtime-topology.md).

### Environment matrix (origins)

| Environment | Operator UI | API / SSE | Cookie SameSite |
|-------------|-------------|-----------|-----------------|
| local | `http://localhost:3000` | `https://127.0.0.1:8443` via a TLS proxy | `Lax` |
| preview | not claimed | not provisioned | `None`+`Secure` if cross-site |
| staging | `https://operator.staging.ibexharness.com` (planned) | `https://api.staging.ibexharness.com` (planned; **no Ingress yet**) | `Strict` when same eTLD+1 |
| production | `https://operator.ibexharness.com` (planned) | `https://api.ibexharness.com` (planned; **no Ingress yet**) | `Strict` + `Secure` + `Domain=.ibexharness.com` |

The Console has one public, non-secret browser setting: `NUXT_PUBLIC_IBEX_ENV`, which only labels the environment in the chrome. Credentials, upstream origins, cookies, and tenant authority stay in the server-only BFF. The BFF rejects a plain-HTTP API origin when a session cookie is present, so local development needs a TLS proxy (or the TLS fixture harness used by the live E2E suite).

### Public (non-secret) Console configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `NUXT_PUBLIC_IBEX_ENV` | No | `local` | Environment label rendered in the Console chrome; never a secret. |

### Server-only Console BFF configuration

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_OPERATOR_API_ORIGIN` | Yes | (none) | Server-only API origin used by the Console BFF; never exposed to the browser | Must be HTTPS when the request carries a session cookie |
| `IBEX_OPERATOR_API_INTERNAL_ORIGIN` | No | (empty) | Server-only internal API origin used only by the Console `/ready` probe | Never exposed to the browser. Empty means liveness only (`upstream:"unchecked"`); the probe is credential-free |
| `IBEX_OPERATOR_SESSION_COOKIE_NAME` | No | `ibex_session` | Access cookie the BFF forwards to the API |
| `CONSOLE_READ_ONLY` | No | unset | Reserved and ignored by the Console; there is no runtime flag, so there is no requirement to set it for live integration. With `CONSOLE_DATA_MODE=live` and `IBEX_OPERATOR_API_ORIGIN` configured, the BFF/UI serves live reads (see [D1_READINESS.md](console/D1_READINESS.md)) and exposes only the three agent lifecycle mutation routes (`POST /api/operator/agents/{agentId}/{activate,pause,archive}`), guarded by owner/admin + `ORG_SETTINGS_WRITE` + TOTP step-up + CSRF/Origin and audited per [ADR-0107](adr/0107-console-agent-lifecycle-mutations.md); every other Console data route remains read-only |

### Cookie / CSRF / provisional JWT (set on **`services/api`**, not in the browser bundle)

| Variable | Required | Default | Description | Notes |
|----------|----------|---------|-------------|-------|
| `DASHBOARD_SESSION_COOKIE_NAME` | No | `ibex_session` | HttpOnly access-token cookie | Issued by API stub in 4.P.0; auth in 4.P.1 |
| `DASHBOARD_REFRESH_COOKIE_NAME` | No | `ibex_refresh` | HttpOnly refresh cookie | Provisional |
| `DASHBOARD_CSRF_COOKIE_NAME` | No | `ibex_csrf` | Readable CSRF double-submit cookie | TTL = refresh TTL |
| `DASHBOARD_CSRF_SECRET` | Yes (prod) | (none) | HMAC material for CSRF tokens | Secret |
| `DASHBOARD_COOKIE_SECURE` | No | `false` | Set `true` in staging/prod | |
| `DASHBOARD_COOKIE_SAMESITE` | No | `lax` | `lax` \| `strict` \| `none` | Invalid values rejected at config load |
| `DASHBOARD_COOKIE_DOMAIN` | No | (none) | e.g. `.ibexharness.com` when UI+API share eTLD+1 | |
| `JWT_ISSUER` | Yes | `ibex-harness` | Issuer claim | |
| `JWT_AUDIENCE` | Yes | `ibex-dashboard` | Audience claim | |
| `JWT_ACCESS_TOKEN_TTL_SECONDS` | No | `3600` | Access TTL | Short-lived |
| `JWT_REFRESH_TOKEN_TTL_SECONDS` | No | `2592000` | Refresh TTL | |
| `JWT_HMAC_SECRET` | Yes when feature on (HS256 path) | (none) | Provisional HS256 secret (≥32 bytes) | **No** `JWT_PRIVATE_KEY_PEM` alias; dual-verify logs `provisional_hs256_verify=1` |
| `JWT_PRIVATE_KEY_PEM` | Yes (auth RS256) | (none) | Auth-only RS256 signing key (other deployments only; v1-single-node uses `JWT_PRIVATE_KEY_FILE`) | Never load on the API or Console |
| `DASHBOARD_JWT_PUBLIC_KEYS_PEM` | Yes when verifying RS256 | (none) | API verifies Auth-issued RS256 session/step-up JWTs (other deployments only; v1-single-node uses `DASHBOARD_JWT_PUBLIC_KEYS_FILE`); local verifier accepts concatenated PEM keys for matching `kid`, but replace with the single new key and do not append old keys as grace | Keep server-only; outside development API delegates to Auth's single active key |
| `DASHBOARD_JWT_PUBLIC_KEYS_FILE` | Yes when verifying RS256 (file form) | (empty) | Path to the public-key PEM, used when the inline PEM is empty; replace the file contents with the single new public key then explicitly recreate API (in v1-single-node stop with `make v1-down`, replace the file, run `make v1-up`; `make v1-up` alone does not recreate on file-content changes) | Inline PEM wins; a set-but-unreadable/empty file fails startup. Keep server-only; do not append old keys as grace |
| `JWT_KEY_ID` | No | `v1` | Expected `kid` in Auth-issued RS256 JWTs (alias `IBEX_API_JWT_KEY_ID`) | Must match Auth's active `kid`; mismatch rejects the token; no supported previous-key grace |
| `IBEX_ENV` / `IBEX_API_ENV` | Yes when operator sessions are enabled | `development` only when feature is off | Explicit API profile: `development`, `staging`, or `production` | Missing explicit profile is rejected at startup when operator sessions are enabled; HMAC sessions are development-only |
| `IBEX_OPERATOR_FEATURE_ENABLED` | No | `false` | Enables provisional `/v1/operator/session` + SSE | Default off until 4.P.1 |
| `IBEX_OPERATOR_ALLOW_RAW_READ` | No | `false` | API per-action kill switch | See global table |
| `IBEX_OPERATOR_ALLOW_EXPORT` | No | `false` | API per-action kill switch | |
| `IBEX_OPERATOR_ALLOW_DELETE` | No | `false` | API per-action kill switch | |
| `IBEX_OPERATOR_ALLOW_REPLAY` | No | `false` | API per-action kill switch | |
| `IBEX_OPERATOR_ALLOW_SECRET_USE` | No | `false` | API per-action kill switch | |

**Rule:** never put secrets in public browser configuration or operator deep links. Never persist a PAT in `localStorage`/URL.

---

## 15.1) Local dev smoke script (`make dev-smoke`)

Used by: **`infra/scripts/smoke_local.sh`** (not read by service binaries)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_PROXY_ADDR` | No | `http://localhost:8080` | Proxy base URL for curl checks |
| `IBEX_DEV_TOKEN` | No | dev seed PAT wire value | Bearer token for smoke requests |
| `IBEX_DEV_AGENT_ID` | No | `00000000-0000-0000-0000-000000000003` | `X-IBEX-Agent-ID` header |
| `IBEX_DEV_ORG_ID` | No | `00000000-0000-0000-0000-000000000001` | Org-scoped auth-probe path |

---

## 15.2) v1-single-node bootstrap directory (`IBEX_V1_BOOTSTRAP_DIR`)

Used by **`infra/scripts/dev-tool.sh`**, **`infra/scripts/gen-v1-secrets.sh`** and the `bootstrap` service's bind mount in
`infra/compose/v1-single-node/compose.yml`. No service binary reads it.

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_V1_BOOTSTRAP_DIR` | No | `infra/compose/v1-single-node/bootstrap` | Host directory the one-shot `bootstrap` service mounts at `/run/ibex` and writes `bootstrap.pat` into |

The one-shot writes the installation's only admin PAT into this directory (directory `0700`, file `0600`). A second
consumer of the same profile — a second Compose project, a test harness, a dependency-triggered start — that mounted the
same directory would write into, and could replace, the credential of the installation already there. Such a consumer
sets its own directory; the ordinary profile leaves the variable unset, so its bind source is unchanged.

**Precedence** is Compose's, with the profile env file as the `--env-file`:

1. a non-empty value in the process environment;
2. otherwise a non-empty value in the selected profile env file (`infra/compose/v1-single-node/.env`, or
   `IBEX_V1_ENV_FILE` for `gen-v1-secrets.sh`), read with `infra/scripts/lib/dotenv.py`;
3. otherwise the profile default.

A set-but-empty **process** value takes the default and does not fall through to the env file: Compose lets an empty
shell value win over the env file, and `:-` then supplies the default. The resolver reproduces that deliberately —
measured with Docker Compose v5.3.1: with the env file naming another directory, `IBEX_V1_BOOTSTRAP_DIR= docker compose
--env-file .env config` still renders `<project>/bootstrap`. An empty value in the env file falls through to the default
in the same way.

**The default and an override are held to different rules.** The profile default keeps the previous behaviour:
it is created when absent (with any missing parent), its existing mode is tightened to `0700`, and it is not refused for
a symlinked ancestor, a non-canonical path, a foreign owner or an existing mode other than `0700`. A checkout reached
through a symlinked `$HOME`, a bind-mounted home or a symlinked worktree therefore keeps working. The default's own
leaf may not be a symlink: `chmod` follows it, so a link there would tighten whatever it points at (the checkout root,
`.git`, or `/`). It is refused before anything is created or chmod-ed, and `gen-v1-secrets.sh` refuses it the same
way: that script runs its unsafe-directory safety loop, its `.env` and master-key checks and its exported-Redis-password
check before it resolves or prepares the bootstrap directory, so a refused generation does not create or chmod it.

An **operator override** is strictly validated and refused rather than repaired. Every failure is a refusal that creates
and modifies nothing, and says so:

- absolute and canonical (`realpath -m` equals the path), ASCII only under `LC_ALL=C`;
- no `..`, `//`, spaces, `:`, `,`, and no symlinked path component;
- strictly inside `$HOME`, `$XDG_STATE_HOME`, `$XDG_RUNTIME_DIR` or `$TMPDIR`;
- not `/`, not `$HOME`, and neither the profile bootstrap directory nor anything inside it. Both sides of that
  comparison are canonicalised, so a checkout reached through a symlinked ancestor cannot hide the profile directory
  behind its link form;
- if it already exists it must be a directory owned by the effective user with mode `0700`. A wrong owner or mode is
  refused, never repaired with `chown`/`chmod`.

`gen-v1-secrets.sh` additionally refuses a bootstrap override that is, or lies inside, `IBEX_V1_SECRETS_DIR` or
`IBEX_V1_CERTS_DIR`. The first is swept at the end of the run — every file set to `0444` so uid 10001 can read the
container copies — so a PAT written there would be exposed by the generator's own permission pass; the second is the TLS
key directory the same run writes and tightens.

Only after every check passes is an override directory created with `mkdir -m 0700`, which creates the leaf only: its
parent must already exist, and no ancestor is created or chmodded. The mode of an existing parent is **not** inspected,
so a parent that is already group- or world-writable is accepted. What is guaranteed is narrower than "no permissive
ancestor can hold the directory": this code never creates an ancestor with the caller's umask, never chmods one, and
creates the leaf itself as `0700`.

Every dev-tool command resolves the directory without creating it, but the two inspection commands do not check the
same things. `v1 bootstrap-dir` **plans and validates**: it applies the precedence above, every override rule, and the
default leaf's symlink and non-directory refusals, so it applies every refusal a start applies before it creates
anything; a start can still fail later, at creation or at its render proof. `v1 bootstrap-bind-source`
**only renders**: it reads the effective value, passes it to the provider and prints the bind source, without validating
anything, so an absolute override that already exists with a foreign owner or a mode other than `0700` (or a
non-canonical path) is printed there and refused by a start. Use `bootstrap-bind-source` to see what the provider would
mount, not to decide whether the value is usable. Before `up` or `run`, dev-tool renders the bootstrap bind source
through the selected provider and store and blocks the command unless it equals the resolved value. The directory is
created only once the render agrees, so a provider that would mount another source refuses with nothing created, and the
`build` a start runs first cannot create or tighten it ahead of that check.
A PAT read is plan-only: `bootstrap-pat` (and the smoke's internal read) resolves the same directory but creates and
chmods nothing, so an absent credential returns the existing missing-PAT result; only `up`/`run` after their render
proof, `gen-v1-secrets.sh`, and the explicit `bootstrap-dir-create` command create the directory. `bootstrap-dir-create`
is the deliberate materialiser (an operator override still refuses a missing parent; the journey creates its own
state-root parent first). `pg-env` prints the running postgres container's effective `POSTGRES_USER`/`POSTGRES_DB`, and
`pg-exec`/`pg-exec-rows` run queries with those settings instead of trusting `.env`.

Only that one path is read out of the render, never the expanded configuration. The render is always performed with
the resolved decision passed explicitly: an override is exported unchanged, and the profile default is exported as an
**empty** value so Compose's `:-` selects the compose file's own `./bootstrap`. The empty value also reproduces a
set-but-empty process value's precedence over the env file, and it keeps a checkout path containing `:` out of the mount
spec until Compose has parsed it (an absolute default would fail as `too many colons`), so `bootstrap-bind-source`, a
start and the PAT read all render the same value for any combination of process value and env-file value. Rendering the
same value is not the same as accepting it: only a start (and `bootstrap-dir`) apply the refusals. `down` and `stop`
never validate, but they cannot forward an unusable value either: Compose parses the mount spec for teardown too, so
`relative/dir` fails as an undefined volume and `a:b:c:d` fails with too many colons.
When the effective value would not parse as a mount source, the variable is omitted (and, when the profile env file
carries it, an empty interpolation value is appended after that env file so the unusable value is not read again), so
Compose interpolates the profile default mount spec. Only the mount spec changes: the profile fixes
`name: ibex-v1-single-node`, so the same project is stopped by name. The command logs the omission, the reason and the
value used; it never substitutes a different directory silently. Relaxed teardown is chosen in code by those two call
sites; no environment variable can select it, so nothing in the invoking environment can start `up` or `run` with an
unvalidated bind source. Under a rootful `sudo -n podman` store the decision is carried as one explicit
`env IBEX_V1_BOOTSTRAP_DIR=<value>` argument on the compose invocation, because `sudo -n` resets the environment; an
override crosses unchanged and the profile default crosses as an empty assignment so Compose still uses its own
`./bootstrap`. That rootful basis is **simulated** in the test suite: a fake `sudo -n` drops the environment and a fake
engine records what arrived. No test invokes real `sudo`.

A private `IBEX_COMPOSE_EXTRA_ENV_FILE` is passed to the v1 Compose invocation as the last `--env-file`, and each
variable name it defines is unset from the inherited process environment by name only (never by value on argv) so its
value wins over an operator export for ordinary Compose interpolation. Pinned podman-compose v1.6.0 parses
`--env-file` as a single string, so only the last `--env-file` flag is loaded and earlier files are ignored. For the
standalone `podman-compose` runtime, dev-tool therefore merges every env file in argument order (profile env file,
optional default interpolation file, extra env file; later files override earlier assignments) into one private 0600
temp file and passes only that merged path to the provider; the temp file is removed on every exit path and its
contents never reach argv, stdout or stderr. Docker Compose and the `podman compose` provider still receive the
separate `--env-file` flags in order. `v1 image-plan` computes the provider's effective
`PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT` and `PODMAN_COMPOSE_DOCKER_COMPOSE_COMPAT` from the same effective layer: the
merged env-file layer for standalone `podman-compose`, or the last env file for the other runtimes. That layer's
`PODMAN_*` keys are then copied over the operator process environment on a rootless invocation, so an env-file value
wins when defined and the process value remains when the layer omits the key; a rootful `sudo -n podman` transport
drops the operator process environment and leaves only the effective env-file layer's values. Docker Compose's native
config always names images with `-`, so the separator is only consulted for the non-native podman-compose render.

`gen-v1-secrets.sh --force` rewrites `.env` from `.env.example`, so it carries `IBEX_V1_BOOTSTRAP_DIR` across from the
previous `.env` when that file set it, and reports the private bootstrap directory among the values it preserved.
Without that, the isolation a second consumer configured would be lost silently even though the private directory still
exists, and the next start and PAT read would return to the profile default.

The `make v1-up` recipe orders these steps differently from that render-then-create rule, by design: it runs
`gen-v1-secrets.sh` **before** `v1 up`, and
the generator creates the bootstrap directory itself, after the same resolver validation and before it writes `.env` and
the file secrets. The directory can therefore exist before the start's render proof runs. The render proof guards the
start: a provider that would render another source still blocks `v1 up` with nothing further created. It does not guard,
and is not claimed to guard, the generator's own creation.

Inspection commands (no make targets exist for these):

```bash
bash infra/scripts/dev-tool.sh v1 bootstrap-dir           # plans and validates every rule; creates nothing
bash infra/scripts/dev-tool.sh v1 bootstrap-bind-source   # renders only: prints the bind source, validates nothing
```

`bootstrap-dir` is the command whose answer a start must agree with; `bootstrap-bind-source` answers what the provider
would mount for the effective value and deliberately does not refuse an unusable one.

## 15.3) C2b/B2 integrated journey (`make v1-journey`)

Used by **`infra/scripts/v1-b2-journey.sh`** (host orchestration only; no service binary reads these). See
[`DEPLOYMENT.md`](DEPLOYMENT.md) for the journey's isolation, build, reserve and evidence rules.

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `IBEX_JOURNEY_PROJECT` | No | `ibex-b2-journey` | Compose project the journey owns and tears down; validated against Compose's project-name rule. A project with existing containers is refused, and an explicit project with an existing Postgres volume needs `IBEX_JOURNEY_ALLOW_EXISTING_VOLUME=1` |
| `IBEX_JOURNEY_ALLOW_EXISTING_VOLUME` | No | `0` | Set to `1` to knowingly reuse an existing Postgres volume on the journey's project; the reuse is recorded in the evidence |
| `IBEX_JOURNEY_BUILD` | No | `0` | Set to `1` to force a build of every build service under the journey project instead of building only missing project-prefixed images |
| `IBEX_JOURNEY_RESERVE_MB` | No | `2048` | Application-plane reserve floor in MiB; the journey blocks when available memory falls below it after a chunk, and the pre-start requirement is this reserve plus the recorded 8,460 MiB TEI peak unless `IBEX_JOURNEY_MIN_AVAILABLE_MB` overrides it. A non-numeric, zero, negative or leading-zero value is refused (exit 2) |
| `IBEX_JOURNEY_RESERVE_REASON` | No | (empty) | Non-secret reason recorded in the evidence when the reserve is overridden |
| `IBEX_JOURNEY_MIN_AVAILABLE_MB` | No | `10508` (2,048 reserve + 8,460 measured TEI peak); `2048` with `--through chunk-A` | Minimum host `MemAvailable` in MiB before the journey starts; below it the run writes `blocked-capacity` before the lock or any container work. The default follows `IBEX_JOURNEY_RESERVE_MB` plus the recorded 8,460 MiB TEI peak (capped by `IBEX_V1_JOURNEY_TEI_MAX_MB`), or only the reserve when `--through chunk-A` exits before TEI starts; an override is recorded with the default. A non-numeric, non-positive or leading-zero value is refused (exit 2) |
| `IBEX_JOURNEY_PROBE_TIMEOUT` | No | `15` | Seconds for one bounded readiness probe inside a service container |
| `IBEX_JOURNEY_TEI_TIMEOUT` | No | `7200` | Overall TEI readiness deadline in seconds (checked between bounded probe attempts) |
| `IBEX_JOURNEY_TEI_WARMUP_TIMEOUT` | No | `300` | Seconds for the forced TEI embed warm-up after readiness |
| `IBEX_JOURNEY_CHAT_ATTEMPTS` | No | `5` | Attempt budget for a transient chat-context assembly fallback |
| `IBEX_JOURNEY_EVIDENCE_POLL` | No | `20` | Seconds to poll the durable evidence row after a successful chat |
| `IBEX_V1_JOURNEY_TEI_MAX_MB` | No | `8900` | TEI cgroup memory peak cap in MiB for the documented footprint; the pre-start requirement uses the lower of this cap and the recorded 8,460 MiB peak. A non-numeric, zero, negative or leading-zero value is refused (exit 2) |
| `IBEX_EVIDENCE_REWRITE` | No | `0` | Set to `1` to let `v1-b2-journey.sh render <evidence-dir>` overwrite an existing `run.md` that differs from the current renderer; default refuses so committed evidence stays byte-identical |

## 16) Local development configuration

There is no root `.env.example`. The tracked Compose reference is
[`infra/compose/dev/.env.example`](../infra/compose/dev/.env.example); invoke it explicitly:

```bash
docker compose -f infra/compose/dev/docker-compose.yml \
  --env-file infra/compose/dev/.env.example up -d
```

Host-run services read exported process variables; copying an example file does not load it. Use the DSN that matches
the process:

```bash
# Go Auth/Proxy
export POSTGRES_DSN='postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable'

# Python Management API
export IBEX_API_DATABASE_URL='postgresql+asyncpg://ibex:ibex@localhost:5432/ibex'
```

The Compose reference also records the local ClickHouse HTTP/native ports (`8123`/`9002`) and MinIO API/console ports
(`9100`/`9101`). Keep credentials local and use the service-specific reference files below for additional variables.

---

## 16.1) Benchmark bot integration (GitHub Actions / CI)

Used by `.github/workflows/benchmark.yml` for cross-repo benchmark publishing and PR comments.

| Variable | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `BENCHMARK_BOT_ENABLED` | repo variable | No | unset (disabled) | When `true`, notify jobs dispatch to `ibexharness-benchmark-bot` after successful main collects (proxy + Memory HNSW + ranking-quality + write-pipeline). Extraction Quality uses a separate notify path (`extraction_benchmark_main_complete`) from `.github/workflows/extraction-eval.yml` |
| `BENCHMARK_BOT_SHA` | repo variable | Yes when PR comments enabled | — | Pinned commit SHA of `ibexharness-benchmark-bot` (no `main` fallback). Used by `.github/actions/setup-benchmark-bot` |
| `BENCHMARK_BOT_RELEASE_TAG` | repo variable | Recommended | — | Release tag for prebuilt `ibex-benchmark-bot-linux-amd64` (e.g. `bot-<7-char-sha>`). Must name `BENCHMARK_BOT_SHA` (`bot-<7>` or `v<7>`); a tag that does not match the pin **fails** the setup step, it is not ignored. The policy is `.github/actions/setup-benchmark-bot/resolve-release.sh` |
| (digest file) | tracked | Yes | — | `.github/actions/setup-benchmark-bot/ibex-benchmark-bot-linux-amd64.sha256` must be the digest of the **same** release's asset. The action reads it before it looks at `BENCHMARK_BOT_RELEASE_TAG`, so it is required even when the tag is unset. Three things move together: `BENCHMARK_BOT_SHA`, the tag, and this file. Setting one alone now **fails** the setup step instead of quietly cargo-building |
| `BOT_RELEASE_SHA` (bot repo) | bot repo variable | Yes | — | The pin that actually controls **publishing**: the bot's `publish-*-benchmark-data.yml` workflows check this out. It must name the same reviewed commit as `BENCHMARK_BOT_SHA`, or the run that publishes is not the code that comments. This is the pin that let publishing run five commits behind the merge-before-publish fix |
| `BENCHMARK_BOT_DISPATCH_TOKEN` | repo secret | Yes when `BENCHMARK_BOT_ENABLED=true` | — | Fine-grained PAT with **Contents: Read and write** on `ibexharness-benchmark-bot` (required for `repository_dispatch`) |
| `BENCHMARK_BOT_APP_ID` | repo secret | Yes when PR comments enabled | — | GitHub App ID (same as bot repo `APP_ID`; posts comments as App, not `github-actions[bot]`) |
| `BENCHMARK_BOT_APP_PRIVATE_KEY` | repo secret | Yes when PR comments enabled | — | App PEM private key |
| `BENCHMARK_BOT_INSTALLATION_ID` | repo secret | Yes when PR comments enabled | — | App installation ID on ibex-harness |

**Cadence:**

- **Every matching PR:**
  - **Benchmarks** and **Memory Benchmarks** upsert one shared sticky comment (`IBEX_BOT_COMMENT`) with Proxy, Memory HNSW, ranking-quality, and write-pipeline sections. No data PR.
  - **Extraction Quality Eval** upserts its own sticky comment via `post-extraction-pr-comment` (setup action `require-subcommand`).
- **Main / schedule collects:** notify jobs dispatch the bot; bot upserts **one** shared data PR on branch `chore/bench-data-publish` (proxy and/or memory suite JSON files in the same PR). Extraction Quality main collects dispatch `extraction_benchmark_main_complete` for the extraction-quality publish path.

**Pinning:** Keep these three in lockstep after each green bot merge:

1. Bot repo `BOT_RELEASE_SHA` = squash commit on bot `main`
2. Harness `BENCHMARK_BOT_SHA` = same SHA
3. Tag `bot-<7-char-sha>`, run bot **Release binary** (uploads binary + `.sha256`), set harness `BENCHMARK_BOT_RELEASE_TAG` to that tag, and update `.github/actions/setup-benchmark-bot/ibex-benchmark-bot-linux-amd64.sha256` to the new digest

Legacy `BENCHMARK_COMMENT_RENDERER_SHA` is deprecated — use `BENCHMARK_BOT_SHA` only. The setup action can `require-subcommand` (Memory collect jobs require `post-hnsw-pr-comment`, `post-ranking-pr-comment`, or `post-write-pr-comment`; Extraction Quality Eval requires `post-extraction-pr-comment`) so a stale release binary cannot silently break CI.

**Rotation:** Rotate `BENCHMARK_BOT_DISPATCH_TOKEN` quarterly. Rotate App private key per bot repo runbook. Update `BENCHMARK_BOT_SHA`, `BENCHMARK_BOT_RELEASE_TAG`, and bot `BOT_RELEASE_SHA` together after security-reviewed bot releases. Current pin after extraction-verify / data-branch ensure fix: tag `bot-fe8a40d` (SHA `fe8a40dff71a636ff83c44043a77a4a8017907a3`) with digest in `.github/actions/setup-benchmark-bot/ibex-benchmark-bot-linux-amd64.sha256`.

---

## 17) Service-Specific `.env.example` Reference Files

Tracked service files are reference lists for the variables consumed by each service; host processes do not auto-load
them. Export their values before starting a service. Examples include:

- `services/proxy/.env.example`
- `services/auth/.env.example`
- `services/relay/.env.example`
- `services/memory/.env.example`
- etc.

Those should list only the variables actually consumed by that service.

---

## 18) Validation Requirements (Must be implemented)

Every service must validate configuration at startup:

- required vars present
- numeric values within bounds
- weights sum to 1.0 where applicable
- URLs parse correctly
- “unsafe dev defaults” rejected in production (e.g., `IBEX_ENV=production` with mock auth)

**Fail-fast** is required: better to crash at startup than to run insecurely.

---

## 19) Common Misconfigurations (and how we prevent them)

1. **Accidentally leaking secrets through public runtime config (Nuxt)**
   - Prevention: only use `NUXT_PUBLIC_*` and `runtimeConfig.public.*` for non-secret values
   - Add a lint rule: any variable name containing `KEY|SECRET|TOKEN|PASSWORD` forbidden in client bundles

2. **Missing org filter in ClickHouse**
   - Prevention: query guard layer rejects queries missing org filter

3. **RLS context not set due to connection reuse**
   - Prevention: use `SET LOCAL` within transaction scope only
   - Add integration tests verifying cross-tenant reads return zero rows

4. **Ranking weights not summing to 1.0**
   - Prevention: validate at startup; reject misconfig

5. **Redis down disables rate limiting**
   - Prevention: local conservative limiter fallback; alert on degraded mode

---

## 20) Changing this registry

When adding, renaming, or retiring a variable:

1. Update this file in the **same PR** as the code that reads it.
2. Mark status accurately: **shipped** vs **planned (phase)** — never document fictional production knobs as required.
3. Sync `.env.example` for the affected service and any Compose notes.
4. If the change implies a new service, package, or infra dependency, update [`services/README.md`](../services/README.md) / [`packages/README.md`](../packages/README.md) / [`infra/README.md`](../infra/README.md) with **evidence + ADR** (same governance as those inventories).
5. Prefer renaming over silent semantic drift (same name, different meaning).

This document is the env-var contract for IBEX Harness. Update it whenever config changes.
