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
`IBEX_MCP_OPERATOR_DATABASE_URL`, `IBEX_MCP_OPERATOR_REDIS_URL`, and a mounted
`IBEX_AUTH_GRPC_CA_FILE`). The image defaults `IBEX_MCP_OPERATOR_HOST=0.0.0.0`
and its CMD refuses an empty override (`${IBEX_MCP_OPERATOR_HOST:?...}`); a
non-loopback container bind requires a protected `IBEX_ENV`. For local
development bind `127.0.0.1`, `::1`, or `localhost`. The settings check validates
the configured host; a manual `uvicorn --host` override is outside it and must
stay loopback for development.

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

`org rate limit → resolve tool → authorize (bitmap) → validate args → timed read →
redact → audit`. Rate limiting runs before tool lookup and authorization so a
malformed or unauthorized call cannot bypass the org budget; the tradeoff is
that unknown or under-scoped calls consume rate-limit budget. Rate-limit audit
events retain the requested tool name.

A shared ASGI `BodyLimitMiddleware` caps every HTTP request body at **16 KiB**
(`IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES=16384`) before parsing. A declared
`Content-Length` over the cap is rejected without reading the body; chunked
bodies are counted and rejected at the same cap; an accepted body is replayed
unchanged. Oversized authenticated requests return `413 PAYLOAD_TOO_LARGE`
(`"Request body too large"`) with the standard envelope, one `X-Request-ID`,
and `docs_url` from `IBEX_MCP_OPERATOR_DOCS_BASE_URL` when set. Bearer
authentication stays outside the cap, so an unauthenticated oversized request
still returns `401`, not `413`. Invalid, negative, or conflicting
`Content-Length` returns `400 VALIDATION_ERROR`
(`"Invalid Content-Length header"`). No request body or content is logged.
Worst-case `evidence.query` JSON-RPC call is ~4,099 escaped bytes (~4× headroom);
the MCP SDK protocol envelope is not bounded in this repo.

Every failure maps to a typed code (`rate_limited`, `rate_limit_unavailable`,
`tool_not_found`, `permission_denied`, `policy_unavailable`, `invalid_params`,
`backend_unavailable`, …). Unknown or cross-tenant resources return
`tool_not_found` or `not_found` (404 semantics), never `permission_denied`, to
avoid existence leaks.

## Authorization caveat (must remain visible)

Authorization is a bitmap check on the AuthService-validated token. The
PolicySnapshot resource/action evaluator of `mcp-gateway-policy.v1` is **not**
wired to a Python verifier, so a `PolicyEvaluator` seam is the only extension
point today. This hole is tracked in GAP-009 and the contract registry; it is not
closed by this service.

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
