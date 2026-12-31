# IBEX MCP Operator Gateway (`services/mcp-operator`)

Read-only MCP resource server for operators (GAP-009). It exposes four
metadata-only tools over Streamable HTTP, gated by bearer auth and the shared
enforcement pipeline in [`packages/mcp_gateway`](../../packages/mcp_gateway). See
[ADR-0086](../../engineering/adr/0086-mcp-operator-gateway.md).

**Default off.** The process serves only `/health`, `/ready`, and `/metrics`
until `IBEX_MCP_OPERATOR_ENABLED=true`. Transport is Streamable HTTP only; stdio
is not implemented by this service.

`IBEX_ENV` defaults to `development` for loopback local runs and accepts only
`development`, `staging`, or `production`; unknown values fail startup.
Development is refused when `IBEX_MCP_OPERATOR_HOST` is not loopback, even while
default-off, because probes and metrics still bind that host. A container must
set `IBEX_ENV=staging` or `production` (and, when enabled,
`IBEX_MCP_OPERATOR_DATABASE_URL`, `IBEX_MCP_OPERATOR_REDIS_URL`,
`IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS`, and a mounted `IBEX_AUTH_GRPC_CA_FILE`).
The image defaults `IBEX_MCP_OPERATOR_HOST=0.0.0.0` and its CMD refuses an empty
override (`${IBEX_MCP_OPERATOR_HOST:?...}`); a non-loopback container bind
requires a protected `IBEX_ENV`. For local development bind `127.0.0.1`, `::1`,
or `localhost`. The settings check validates the configured host; a manual
`uvicorn --host` override is outside it and must stay loopback for development.

## Tools

| Tool | Scope | Permission bit | Returns |
| --- | --- | --- | --- |
| `session.get` | `operator.read` | `OPERATOR_METADATA_READ` | Redacted session metadata |
| `run.get` | `runs.read` | `TRACE_READ` | Redacted evidence-run metadata |
| `evidence.query` | `evidence.read` | `OPERATOR_REDACTED_READ` | Redacted evidence-run list |
| `budget.get` | `budget.read` | `BILLING_READ` | Budget periods (cached cents) |

All tools are `read_only`. No mutating tool can be registered. No tool accepts an
`org_id`/`agent_id` argument — identity comes only from the validated token.

## Enforcement order (fail closed)

`org rate limit → resolve tool → authorize (PolicySnapshot, or development
bitmap fallback) → validate args → timed read → redact → audit`. Rate limiting
runs before tool lookup and authorization so a malformed or unauthorized call
cannot bypass the org budget; the tradeoff is that unknown or under-scoped calls
consume rate-limit budget. Rate-limit audit events retain the requested tool
name.

When `IBEX_MCP_OPERATOR_ENABLED=true`, a shared ASGI `BodyLimitMiddleware` caps
every HTTP request body at **16 KiB** (`IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES=16384`)
before parsing. A declared `Content-Length` over the cap is rejected without
reading the body; chunked bodies are counted and rejected at the same cap; an
accepted body is replayed unchanged. Independently of byte size, the shared
ASGI body gate also rejects a request requiring more than 16,384 `http.request`
ASGI messages with `413 PAYLOAD_TOO_LARGE` (a fail-closed ASGI-message count
bound, not an HTTP chunk count). On protected `/mcp`, bearer authentication
stays outside the cap: an unauthenticated oversized `/mcp` request returns `401`,
while an authenticated oversized request returns `413 PAYLOAD_TOO_LARGE`
(`"Request body too large"`) with the standard envelope, one `X-Request-ID`,
and `docs_url` from `IBEX_MCP_OPERATOR_DOCS_BASE_URL` when set. Probe routes
(`/health`, `/ready`, `/metrics`) are not bearer-protected and receive the body
cap when the gateway is enabled. When disabled, only `/health`, `/ready`, and
`/metrics` are served and there is no body cap. Invalid, negative, or
conflicting `Content-Length` returns `400 VALIDATION_ERROR`
(`"Invalid Content-Length header"`). No request body or content is logged.
Worst-case `evidence.query` JSON-RPC call is ~4,099 escaped bytes (~4× headroom);
the MCP SDK protocol envelope is not bounded in this repo.

Every failure maps to a typed code (`rate_limited`, `rate_limit_unavailable`,
`tool_not_found`, `permission_denied`, `policy_unavailable`, `invalid_params`,
`backend_unavailable`, …). Unknown or cross-tenant resources return
`tool_not_found` or `not_found` (404 semantics), never `permission_denied`, to
avoid existence leaks.

## PolicySnapshot evaluation

When `IBEX_MCP_OPERATOR_POLICY_PUBLIC_KEYS` is configured, each call is
authorized by an AuthService-issued `policy-snapshot.v1` envelope:

1. The caller's request-scoped bearer is presented to AuthService for the
   existing `ValidateToken` check and forwarded to
   `AuthService.IssuePolicySnapshot` as gRPC metadata; it is never logged,
   audited, or passed to a tool.
2. The Python verifier requires `RS256` / PKCS#1 v1.5 over canonical JCS claims,
   verifies the claim digest, rejects unknown or explicitly revoked key ids
   (`IBEX_MCP_OPERATOR_POLICY_REVOKED_KEY_IDS`), enforces the epoch floor
   (`IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH`), and applies the 60-second read-class
   freshness bound with 5-second clock skew. The key set requires an RSA >=2048
   public key per entry, rejects duplicate trimmed key ids and duplicate JSON
   properties, and a positive min epoch requires configured keys. Unsupported
   key algorithms, non-text or overlong revoked key ids, and out-of-range epochs
   fail configuration with `ValueError`. Envelope payload and signature must be
   bytes, bytearray, or memoryview (normalized to exact bytes; other types are
   malformed), and a supplied clock must be callable and return a `datetime`.
   The verifier rejects missing envelopes, non-envelope values, and mappings
   missing envelope fields as malformed; non-string key-set JSON raises
   `TypeError` (the builder wraps it to `ValueError`).
3. The snapshot must bind the same `org_id`, subject (user id, else token id),
   and selected agent as the validated token. A snapshot that widens the token's
   permissions is denied; the typed tool scope must be present in the snapshot.
4. Verification or issuance-denial failures return `permission_denied`; an
   issuance or transport outage fails closed as `policy_unavailable`.

**Protected profiles require the policy key set when enabled.** In
`development`, an enabled operator without policy keys keeps the bitmap
`PolicyEvaluator` fallback; that fallback is not available in `staging` or
`production`.

### Descriptor-change re-verification

A verified snapshot cached for a caller binding is keyed by the tool name and
its canonical descriptor hash. If a tool descriptor changes, every cached
envelope for that tool is purged and a fresh snapshot is issued and verified
against policy before the changed descriptor can be used. Signature, digest,
binding, epoch, and freshness are re-verified on every call, including cache
hits. A changed descriptor whose scope is not granted is denied.

## Audit

Audit is metadata-only and never blocks the read. `ibex.mcp_tool_calls` gained
rich, non-content columns in ClickHouse migration
`000008_mcp_tool_calls_rich_audit`: `tool_version`, `descriptor_hash`, `scope`,
`scope_ok`, `decision`, `principal_id`, `token_id`, `policy_source`,
`policy_snapshot_id`, `policy_snapshot_digest`, and `policy_epoch` (all with
defaults so `services/mcp-memory` inserts keep working). Without a ClickHouse URL
the same fields are emitted only to structured logs. No arguments, prompts,
tokens, or result content are written; persistence is best-effort: a full queue
drops events, failed inserts are not retried, and a sink write is not
transactional evidence and does not replace the evidence relay.

## Remaining limits

GAP-009 remains open. There is no separate resource/action policy store, no
downstream credential exchange, no hosted/HA support, and no mutating tool.
PolicySnapshot evaluation is local runtime evidence only; it does not accept
`mcp-gateway-policy.v1` or certify `staging`/`production` operation.

## Run locally

```bash
uv sync --all-extras
IBEX_ENV=development \
IBEX_MCP_OPERATOR_ENABLED=true \
IBEX_MCP_OPERATOR_DATABASE_URL=postgresql+asyncpg://ibex_app:ibex_app@127.0.0.1:5432/ibex \
IBEX_AUTH_GRPC_ADDR=127.0.0.1:9091 \
uv run uvicorn app.main:app --host 127.0.0.1 --port 8091
```

See [`.env.example`](.env.example) for every setting.

## Tests

```bash
uv run pytest -q                      # unit (no DB)
uv run pytest -m integration -q       # live PostgreSQL (RLS + cross-tenant)
```

Integration tests skip unless a PostgreSQL URL is configured via
`IBEX_MCP_OPERATOR_TEST_DATABASE_URL` (or `IBEX_DATABASE_URL`/`DATABASE_URL`).
