# Proxy service

Go service for the IBEX Harness LLM proxy.

## Platform endpoints (no auth)

- `GET /health` — liveness (`{"status":"ok","checks":{}}`; [ADR-0022](../../engineering/adr/0022-health-check-contract.md))
- `GET /ready` — readiness; critical: `auth_grpc` (ValidateToken probe), `redis` (`PING`); advisory: `postgres` (`SELECT 1` when `POSTGRES_DSN` set), `selfhosted_llm` (`GET /models` when self-hosted enabled), `tokenizer` (ground-truth self-test when registry loaded)
- `GET /metrics` — Prometheus text metrics

## Protected endpoints (Bearer PAT + agent header required)

All protected routes require:

- `Authorization: Bearer <pat>`
- `X-IBEX-Agent-ID: <uuid>` — must be an **active** agent owned by the token's org ([ADR-0016](../../engineering/adr/0016-agent-identity-verification.md))

- `GET /v1/internal/auth-probe` — returns `{org_id, permissions}` for the caller token
- `GET /v1/orgs/{org_id}/auth-probe` — same; path `org_id` must be UUID; **403** if path org ≠ token org
- `POST /v1/chat/completions` — auth + agent verify + `ProxyChatCompletion`; body limit + JSON Content-Type; semantic validation; rate limit; provider routing (default `IBEX_LLM_MODE=mock` → HTTP **200** for registered models; `live` + `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `IBEX_SELFHOSTED_ENABLED` for real upstream). Non-streaming success responses pass through `packages/responsepipeline` (typed decode → stages → re-encode; noop default preserves upstream bytes verbatim — [ADR-0044](../../engineering/adr/0044-response-pipeline-non-streaming.md)). **501** `PROVIDER_NOT_CONFIGURED` means the **model is not in the registry**, not that forwarding is missing. Also: **429** `RATE_LIMITED`; **400** `MISSING_AGENT_ID` / `VALIDATION_ERROR` / `INVALID_JSON`; **403** `AGENT_NOT_AUTHORIZED` / `AGENT_SUSPENDED`; **413** / **415** per [ADR-0013](../../engineering/adr/0013-proxy-input-validation-and-error-envelope.md). Mock is rejected when `IBEX_ENV=production`.

Auth validates via gRPC `ValidateToken` ([ADR-0011](../../engineering/adr/0011-proxy-auth-client.md)). Agent ownership via gRPC `ValidateAgent` ([ADR-0016](../../engineering/adr/0016-agent-identity-verification.md)). Parse: [ADR-0012](../../engineering/adr/0012-proxy-request-normalization.md). Validation + envelope: [ADR-0013](../../engineering/adr/0013-proxy-input-validation-and-error-envelope.md). Rate limiting: [ADR-0015](../../engineering/adr/0015-proxy-rate-limit-skeleton.md), with current dependency-failure behavior in [ADR-0081](../../engineering/adr/0081-fail-closed-proxy-runtime-controls.md). Directive resolve (m2.3.2): Redis cache with Postgres fallback via `POSTGRES_DSN` (`openProxyPostgres` / `directive.PostgresStore.Load`) when Redis is also configured. Session lifecycle (m2.4.3): when `POSTGRES_DSN` is set, chat resolves/mints sticky `X-IBEX-Session-ID` (= `sessions.external_id`, not row `id`), optionally via Redis key `session:{org_id}:{agent_id}:{external_id}`, echoes that external id on stream and non-stream responses (including GetOrCreate fail-open sticky-only), and enqueues `AppendCheckpoint` on a bounded non-dropping async pool (detached Background+timeout per task, drained on shutdown). GetOrCreate failures fail open (sticky header kept; checkpoint skipped). Idle sweeper (m2.4.4): background ticker marks stale `active` sessions `abandoned` (`IBEX_SESSION_IDLE_TIMEOUT` / `IBEX_SESSION_SWEEP_INTERVAL`), invalidates Redis session keys, and uses a Postgres advisory lock across replicas. Explicit `X-IBEX-Session-End` → `completed` may be wired later; idle path uses `abandoned`. Directive injection (m2.3.3): handler applies `packages/injection.Inject` (`system_first` / `system_append` / `user_prepend`) to `provider.Request.Messages` before `Complete` ([ADR-0031](../../engineering/adr/0031-system-prompt-injection.md)); directive content is never logged. Fail closed: token auth outage → **503** `SERVICE_DEGRADED`; agent verify outage → **503** `AUTH_UNAVAILABLE`; configured rate-limit Redis operation failure → **503** `SERVICE_DEGRADED` before provider work.

## Middleware order

```text
metrics → requestContext → responseHeaders → logging → mux

POST /v1/chat/completions:
  bodyLimit → contentType → auth → agentVerify → rateLimit → directiveResolve → chatParse → providerRouting → handler
  handler: Assemble (in-handler when IBEX_CONTEXT_ENABLED + client; not a middleware hop) → inject → Complete

POST /v1/sessions/{external_id}/terminate:
  auth → agentVerify → rateLimit → handler
  handler: Complete session; async HTTP enqueue to worker (ADR-0072) when status=completed

GET /v1/internal/auth-probe:
  auth → agentVerify → rateLimit → handler

GET /v1/orgs/{org_id}/auth-probe:
  pathOrgUUID → auth → agentVerify → rateLimit → handler
```

Protected responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` when rate limiting is enabled. **429** responses also include `Retry-After`.

All responses include `X-Request-ID`, `X-Trace-ID`, and `X-Response-Time` (configurable header names via env).

Request IDs use **UUID v7** when generated ([ADR-0017](../../engineering/adr/0017-request-id-strategy.md)). Valid inbound UUIDs (v4 or v7) on `IBEX_REQUEST_ID_HEADER` are honoured; invalid values are replaced. The same ID appears in JSON error `request_id` and is propagated to auth gRPC calls via `x-request-id` metadata (`packages/reqid`).

## Configuration

See [.env.example](.env.example).

| Variable | Default | Notes |
| --- | --- | --- |
| `IBEX_ENV` | (required explicitly) | `development`, `staging`, or `production`; missing/empty is rejected so deployments cannot inherit a development profile |
| `IBEX_PORT` | `8080` | HTTP listen port |
| `REDIS_URL` | (empty in development) | Required outside development for shared rate limiting; Redis operation failure returns `503 SERVICE_DEGRADED` before provider work. Development may omit it and use the explicit Noop limiter. |
| `IBEX_AUTH_GRPC_ADDR` | `127.0.0.1:9091` | Auth gRPC target |
| `IBEX_AUTH_GRPC_CA_FILE` | (empty; required outside development) | PEM CA bundle used to verify AuthService TLS (ADR-0097 §4). Outside development the proxy pins this CA and fails startup if it is missing; development may omit it for the plaintext local AuthService |
| `IBEX_AUTH_VALIDATE_TIMEOUT` | `50ms` | Per-request validate budget (also bounds `IssuePolicySnapshot`) |
| `IBEX_PROXY_POLICY_PUBLIC_KEYS` | (empty; stage disabled) | JSON `key_id` → PEM RSA public keys for `policy-snapshot.v1` verification (GAP-002); required outside development when protected routes are mounted. The same generated public key set is consumed independently by context assembly as `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE`; no new keyset is generated |
| `IBEX_PROXY_POLICY_PUBLIC_KEYS_FILE` | (empty) | Path to the JSON policy key set, used when `IBEX_PROXY_POLICY_PUBLIC_KEYS` is empty; inline JSON wins and an unreadable/invalid file fails startup |
| `IBEX_PROXY_POLICY_MIN_EPOCH` | `0` | Minimum accepted policy-signing epoch; pair with auth epoch and context `IBEX_CONTEXT_POLICY_MIN_EPOCH` (>= 1 in protected profiles) |
| `IBEX_PROXY_POLICY_REVOKED_KEY_IDS` | (empty) | Comma-separated policy-signing key ids trimmed, empty fields ignored, duplicates removed; rejected even if present in the public key set; requires policy keys configured (non-empty list without keys fails startup); rejected envelopes return `403 SNAPSHOT_KEY_UNKNOWN`. Read at proxy startup from the process environment; changing it requires recreating the container with the new environment (for example `make v1-down && make v1-up` or `compose up -d --force-recreate`), not just `docker compose restart`, which reuses the existing container environment. Context has its own `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS` and must be recreated too when revoking; no live propagation is claimed |
| `IBEX_CONTEXT_ENABLED` | `false` | Master switch for Assemble on chat path; `false` = Phase 2 directive-only. With a target set, rejected outside `IBEX_ENV=development` unless `IBEX_CONTEXT_COLOCATED=true` (the context server has no TLS) |
| `IBEX_CONTEXT_COLOCATED` | `false` | Fail-closed opt-in (ADR-0097 §4): the context process shares the proxy's network namespace and binds a loopback IP literal. It never relaxes the loopback-target rule |
| `IBEX_CONTEXT_EMBED_METADATA` | `false` | Embed top-level `ibex` JSON in non-streaming responses (3.5.D.3) |
| `IBEX_CONTEXT_GRPC_TARGET` | `127.0.0.1:9092` | Context assembly gRPC dial target (empty skips dial); must resolve to loopback when context is enabled |
| `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` | (empty) | Shared caller token sent as exactly one `x-ibex-context-service-token` metadata entry ([ADR-0096](../../engineering/adr/0096-context-grpc-caller-authentication.md)); required when enabled and the target is set. Secret; never logged |
| `IBEX_CONTEXT_ASSEMBLE_TIMEOUT` | `45ms` | Per-call AssembleContext budget (fail-open) |
| `IBEX_AUTH_CACHE_ENABLED` | `true` | Bloom + LRU in front of ValidateToken |
| `IBEX_MAX_REQUEST_BODY_BYTES` | `1048576` | Chat body cap (1 MiB) |
| `IBEX_REQUEST_ID_HEADER` | `X-Request-ID` | Incoming/outgoing request ID |
| `IBEX_TRACE_ID_HEADER` | `X-Trace-ID` | Trace ID header |
| `IBEX_ERROR_DOCS_BASE` | (empty) | Optional `docs_url` prefix |
| `IBEX_RATE_LIMIT_DEFAULT_RPM` | `60` | Org/agent requests per minute (agent uses default until 4.B.2) |
| `IBEX_RATE_LIMIT_GLOBAL_RPM` | `100000` | Shared RPM ceiling across all proxy instances using the same Redis namespace/deployment |
| `IBEX_RATE_LIMIT_ORG_OVERRIDES` | (empty) | `uuid=rpm,uuid2=rpm2` |
| `POSTGRES_DSN` | (empty) | Postgres for directive reads + session store/lifecycle when set |
| `IBEX_DIRECTIVE_CACHE_TTL` | `60s` | Redis TTL for directive cache keys `{org_id}:directive:{agent_id}` |
| `IBEX_SESSION_CACHE_TTL` | `60s` | Redis TTL for `session:{org_id}:{agent_id}:{external_id}` |
| `IBEX_SESSION_CHECKPOINT_WORKERS` | `8` | Async checkpoint workers |
| `IBEX_SESSION_CHECKPOINT_QUEUE` | `256` | Checkpoint queue capacity (non-dropping) |
| `IBEX_SESSION_GETORCREATE_TIMEOUT` | `50ms` | Hot-path GetOrCreate deadline (fail-open) |
| `IBEX_SESSION_IDLE_TIMEOUT` | `45m` | Idle `active` → `abandoned` threshold (`updated_at`) |
| `IBEX_SESSION_SWEEP_INTERVAL` | `1m` | Sweeper ticker interval (≤ idle timeout) |
| `IBEX_LLM_MODE` | `mock` | `mock` (in-process stub) or `live` (register configured vendors). Rejected when `IBEX_ENV=production` |
| `OPENAI_API_KEY` | (empty) | Registers OpenAI when `live` and set |
| `OPENAI_BASE_URL` | OpenAI default | Optional upstream base URL |
| `IBEX_LLM_EXTRA_MODELS` | (empty) | Comma-separated extra OpenAI model IDs (require capability overlays) |
| `ANTHROPIC_API_KEY` | (empty) | Registers Anthropic when `live` and set ([ADR-0040](../../engineering/adr/0040-anthropic-provider-adapter.md)) |
| `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` | Anthropic API base |
| `ANTHROPIC_EXTRA_MODELS` | (empty) | Extra Claude model IDs (require capability overlays) |
| `IBEX_MODEL_CAPABILITY_OVERLAYS` | (empty) | JSON array of `ModelCapability` rows for ExtraModels / self-hosted models ([ADR-0041](../../engineering/adr/0041-model-capability-registry.md)) |
| `IBEX_SELFHOSTED_ENABLED` | `false` | Register OpenAI-compatible self-hosted backend ([ADR-0042](../../engineering/adr/0042-self-hosted-openai-compatible-adapter.md)) |
| `IBEX_SELFHOSTED_BASE_URL` | (empty) | Must end with `/v1` when enabled |
| `IBEX_SELFHOSTED_MODELS` | (empty) | Comma-separated model IDs (require overlays with `provider:"openai"`) |
| `IBEX_SELFHOSTED_API_KEY` | (empty) | Optional bearer; omitted when empty |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_FAILURES` | `5` | Self-hosted consecutive-failure trip threshold |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_COOLDOWN_SECONDS` | `30` | Breaker cool-down / Retry-After (integer seconds; all providers) |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_WINDOW_SECONDS` | `30` | Hosted OpenAI/Anthropic rolling window |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_BUCKET_PERIOD_SECONDS` | `3` | Rolling-window bucket width |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_MIN_SAMPLES` | `10` | Min samples before rolling trip |
| `IBEX_PROVIDER_CIRCUIT_BREAKER_FAILURE_RATE` | `0.5` | Rolling failure-rate threshold (0–1] |
| `IBEX_PROVIDER_FALLBACK_MAX_DEPTH` | `1` | Max policy fallback hops after primary Complete failure |
| `IBEX_IDEMPOTENCY_TTL` | `24h` | Idempotency-Key Redis TTL (non-streaming chat) |
| `IBEX_IDEMPOTENCY_REDIS_TIMEOUT` | `50ms` | Idempotency Redis budget |
| `IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE` | `2m` | Durable idempotency claim lease; heartbeat interval is `max(1s, lease/3)`; minimum 3s (ADR-0104) |
| `IBEX_PROXY_EVIDENCE_MODE` | `post_response` | Evidence acknowledgement boundary: `post_response` (default, fail-open finalizer) or `response_bound` (synchronous certified write before the chat response; requires `POSTGRES_DSN`; streaming rejected with `400`) |
| `IBEX_PROXY_EVIDENCE_TIMEOUT` | `2s` | Bounds the synchronous response-bound evidence preflight and write (`100ms`..`30s`) |
| `IBEX_TOKENIZER_MODE` | `local` | `local` only in G2.M1 (`service`/`dual` rejected at validate) |
| `IBEX_TOKENIZER_ASSET_DIR` | (bundled) | Optional BPE override directory (`o200k_base.tiktoken`, etc.) |
| `CLICKHOUSE_DSN` | (empty) | Optional `llm_traces` writer |
| `CLICKHOUSE_INSERT_BATCH_SIZE` | `500` | Trace insert batch size |
| `CLICKHOUSE_INSERT_FLUSH_MS` | `200` | Trace flush interval |

Full registry: [ENVIRONMENT_VARIABLES.md](../../engineering/ENVIRONMENT_VARIABLES.md).

## Context assembly (3.5.D)

Hot-path wiring is shipped in **3.5.D.2** (`IBEX_CONTEXT_ENABLED` + `contextclient.Assemble`):
fail-open to Phase 2 directive injection when disabled, nil client, Skip-Memory, or Assemble Fallback.
Response headers `X-IBEX-Memories-Injected` / `X-IBEX-Context-Tokens` / `X-IBEX-Context-Fallback`
are set when Assemble was attempted (stream and non-stream, including provider failure responses).
Embedded `ibex` JSON metadata is shipped in **3.5.D.3** behind `IBEX_CONTEXT_EMBED_METADATA`
(`IBEXMetadataStage` on the non-streaming response pipeline; streaming remains headers-only).

### Caller authentication (ADR-0096)

Every `AssembleContext` call carries exactly one `x-ibex-context-service-token` metadata
entry built once from `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`. The client attaches that entry and
forwards no caller metadata, so a duplicate token or the auth-service `x-ibex-service-token`
cannot reach the wire. On startup the proxy probes the server with `SearchMemories`:
`UNAUTHENTICATED` fails startup naming `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`; `UNIMPLEMENTED` is
recorded as **unproven**, because the stub method returns the same code on a server with no
caller guard at all, so the proxy logs a warning and continues; a transport failure is also
non-fatal because per-request assembly is fail-open.

Config validation requires the token when `IBEX_CONTEXT_ENABLED=true` and
`IBEX_CONTEXT_GRPC_TARGET` is non-empty, requires that target to resolve exclusively to
loopback (the token is cleartext metadata), and rejects context enabled outside
`IBEX_ENV=development` unless `IBEX_CONTEXT_COLOCATED=true` declares that the context
process shares the proxy's network namespace and binds a loopback IP literal (ADR-0097 §4).
The opt-in never relaxes the loopback rule: a non-loopback target is still rejected.

The proxy also verifies signed `policy-snapshot.v1` envelopes on protected routes and, once
verified, retains the exact envelope in request context and forwards it unchanged in
`AssembleContextRequest.policy_snapshot` (field 14, ADR-0102). In staging/production a missing
verified envelope skips the RPC and keeps the directive-only fallback; the context server
independently verifies the forwarded envelope against the same generated policy public key set
(`IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE`, `IBEX_CONTEXT_POLICY_MIN_EPOCH >= 1`,
`IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`) and binds the principal's org/agent, snapshot id/digest, and
permissions to the signed claims; a user `principal_id` must match the signed subject, or a service `token_id` must match the signed subject and `principal_id` the signed agent (those caller-declared fields remain unsigned)
(those fields themselves remain unsigned). Development without policy keys preserves the legacy
unsigned compatibility path.

The shared caller token authenticates the hop, not an end user. `PrincipalContext` itself
remains unsigned: only the fields bound by the verified signed snapshot gain cryptographic
authority, while correlation fields (`request_id`, `trace_id`, `source`, etc.) and selector
fields remain non-authority. The hop is still loopback-only plaintext with a shared secret, no
per-user token validation, no live key-revocation propagation (restart/recreate both containers),
and a valid snapshot can be replayed within its freshness window. Tenant isolation remains a
proxy-side property of the verified auth claims.

## Response-bound evidence (gated)

`IBEX_PROXY_EVIDENCE_MODE=response_bound` is an operator-directed, gated mode (ADR-0097 amendment
2026-12-30). The default remains `post_response`.

- A durable 200 returns the normal provider body/status only after the certified evidence write or
  replay succeeds. Checkpointing remains post-response.
- If evidence cannot be certified, the proxy fails closed with `503 EVIDENCE_UNAVAILABLE`
  (`Evidence is temporarily unavailable`), without the provider completion body.
- Streaming (`stream=true`) is rejected with `400 VALIDATION_ERROR` (field `stream`, code
  `UNSUPPORTED`) before session resolve, idempotency, or provider work.
- If evidence persistence fails after the provider responds, the provider has already served and been
  billed on a `503`: the budget hold is settled (never released), and the deterministic `503` is
  committed under `Idempotency-Key`. A same-key retry
  replays that `503` instead of calling the provider again; use a new key to retry. Requests without
  an `Idempotency-Key` are not deduped.
- Pre-provider session/fence preflight fails closed before budget admission or the provider call,
  and releases any pending idempotency claim.
- There is no uncertified `202` path in this slice. No `required_evidence` gate is added, and the
  relay/evidence-acknowledgement and tenant-isolation gaps remain open.
- Logging records only outcome, request_id, and org_id; no evidence payload or provider body is
  logged.
- `post_response` behavior is unchanged.

## Next (Phase 2.5+) — remaining planning baseline

Anthropic adapter, model capability registry, self-hosted OpenAI-compatible adapter,
tokenizer registry, non-streaming response pipeline, and Track D proxy integration
(m3.5.D.1–D.5: context client, handler wiring, response headers/metadata, extraction
enqueue, config/env audit) are shipped. Still planned:

- Streaming response pipeline design (G3.M2)

Paths and env names may change during implementation — update this README and `ENVIRONMENT_VARIABLES.md` when they land.

## Run locally

Start **auth first**, then proxy. Chat requires a real PAT with `ProxyChatCompletion` permission (create via [auth CreateToken](../auth/README.md#grpc-examples-grpcurl) — replace `<pat>` below).

### Bash

Terminal 1 — auth:

```bash
make compose-dev-up && make db-migrate
IBEX_ENV=development POSTGRES_DSN=postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable \
  IBEX_GRPC_PORT=9091 go run ./services/auth/cmd/auth
```

Terminal 2 — proxy:

```bash
IBEX_ENV=development IBEX_AUTH_GRPC_ADDR=127.0.0.1:9091 REDIS_URL=redis://localhost:6379/0 \
  POSTGRES_DSN=postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable \
  go run ./services/proxy/cmd/proxy
```

### Windows (PowerShell)

Replace `REPO_ROOT` with your clone path (for example `C:\dev\ibex-harness`).

Terminal 1 — auth:

```powershell
$RepoRoot = 'C:\path\to\ibex-harness'   # set to your clone
Set-Location $RepoRoot
make compose-dev-up
make db-migrate
$env:IBEX_ENV = "development"
$env:POSTGRES_DSN = "postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable"
$env:IBEX_GRPC_PORT = "9091"
go run ./services/auth/cmd/auth
```

Terminal 2 — proxy (new window; auth must stay running):

```powershell
$RepoRoot = 'C:\path\to\ibex-harness'   # set to your clone
Set-Location $RepoRoot
$env:IBEX_ENV = "development"
$env:IBEX_AUTH_GRPC_ADDR = "127.0.0.1:9091"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:POSTGRES_DSN = "postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable"
go run ./services/proxy/cmd/proxy
```

## Verify

```bash
curl -s http://localhost:8080/health
curl -s -H "Authorization: Bearer <pat>" -H "X-IBEX-Agent-ID: <agent-uuid>" http://localhost:8080/v1/internal/auth-probe
```

Chat (bash):

```bash
# A non-streaming chat completion must carry an Idempotency-Key once the durable
# ledger is wired, and POSTGRES_DSN above wires it. Without the header the proxy
# answers 400 VALIDATION_ERROR and never calls the provider, with
# field_errors[0].field = "header.Idempotency-Key". Use a fresh key per logical
# request: the same key replays the stored response instead of calling the
# provider again.
curl -s -X POST http://localhost:8080/v1/chat/completions \
  -H "Authorization: Bearer <pat>" \
  -H "Content-Type: application/json" \
  -H "X-IBEX-Agent-ID: 550e8400-e29b-41d4-a716-446655440000" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{"model":"gpt-4o-mini","messages":[{"role":"user","content":"hello"}]}'
# expect HTTP 200 under default IBEX_LLM_MODE=mock (registered model)
# 400 VALIDATION_ERROR when Idempotency-Key is missing (ledger wired by POSTGRES_DSN)
# 501 PROVIDER_NOT_CONFIGURED only if the model is not in the registry
```

Without a PostgreSQL DSN no ledger is wired and the header is optional; Redis then dedupes when a key is supplied and the request proceeds without dedupe when it is not.

Chat (PowerShell — do not use bash `\` line continuation):

```powershell
$headers = @{
  Authorization = "Bearer <pat>"
  "Content-Type" = "application/json"
  "X-IBEX-Agent-ID" = "550e8400-e29b-41d4-a716-446655440000"
  # Required while POSTGRES_DSN is set; a fresh key per logical request.
  "Idempotency-Key" = [guid]::NewGuid().ToString()
}
$body = '{"model":"gpt-4o-mini","messages":[{"role":"user","content":"hello"}]}'
Invoke-RestMethod -Uri http://localhost:8080/v1/chat/completions -Method POST -Headers $headers -Body $body
```

Validation error example (**400**):

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed",
    "request_id": "...",
    "timestamp": "...",
    "field_errors": [
      { "field": "model", "code": "REQUIRED", "message": "model is required" }
    ]
  }
}
```

## Tests

```bash
make proto-gen
go test ./services/proxy/...
go test -tags=integration ./services/proxy/...
# Phase 1 security gate (M1.5.1 — 31 SEC cases)
go test -tags=integration -run Security ./services/proxy/...
```

Security integration tests live in `proxy_security_sec*_test.go` with shared helpers in `proxy_security_helpers_test.go`. CI runs them in the required `security-integration` job.

**Windows integration tests** — default Postgres is port **5433** (`make compose-test-up`), or point at dev Postgres on **5432**:

```powershell
make compose-test-up
go test -tags=integration ./services/proxy/...

# Or reuse compose-dev-up Postgres:
$env:POSTGRES_TEST_DSN = "postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable"
go test -tags=integration ./services/proxy/...
```
