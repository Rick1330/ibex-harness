# MCP Memory Server (`services/mcp-memory`)

Python MCP resource server for tenant-scoped memory tools. The current surface uses Streamable HTTP, AuthService validation, memory HTTP calls, org-wide Redis rate limiting, metrics, and an asynchronous audit pipeline.

## Current contract

- **Transport:** Streamable HTTP at `/mcp`; stdio is local-only and must be disabled in production.
- **Auth:** Bearer token → `AuthService.ValidateToken`; rejects fail closed and are audited.
- **Tools:** `search_memory`, `write_memory`, `record_feedback`, and `get_memory_lineage` through `IBEX_MEMORY_HTTP_URL` with `metadata.mcp_source=mcp_explicit` for writes. `get_memory_lineage` reads the bounded relationship chain (`max_depth` 1–5, default 3) and passes `ValidateAgent` for agent-scoped principals.
- **Failure codes:** `unauthorized`, `auth_unavailable`, `permission_denied`, `invalid_params`, `rate_limited`, `rate_limit_unavailable`, `backend_unavailable`, `not_found`, `backend_error`. A memory-service `404` (entity outside the caller's org or agent) maps to `not_found` for every memory tool; it is never an empty success.
- **Rate limit:** org-wide Redis calendar-minute budget; over-limit returns `isError` / `rate_limited`. Development may use the explicit no-Redis exception; staging and production require Redis and return `rate_limit_unavailable` rather than admitting calls when Redis fails.
- **Probes:** `/health`, `/ready`, `/metrics`, and `/.well-known/oauth-protected-resource`.
- **Request body cap:** a shared ASGI `BodyLimitMiddleware` caps every HTTP request body at **128 KiB** (`IBEX_MCP_MAX_REQUEST_BODY_BYTES=131072`) before parsing. A declared `Content-Length` over the cap is rejected without reading the body; chunked bodies are counted and rejected at the same cap; an accepted body is replayed unchanged. Independently of byte size, the shared ASGI body gate also rejects a request requiring more than 16,384 `http.request` ASGI messages with `413 PAYLOAD_TOO_LARGE` (a fail-closed ASGI-message count bound, not an HTTP chunk count). On protected `/mcp`, bearer authentication stays outside the cap: an unauthenticated oversized request returns `401`, while an authenticated oversized request returns `413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with the standard envelope, one `X-Request-ID`, and `docs_url` from `IBEX_MCP_DOCS_BASE_URL` when set. Probe routes (`/health`, `/ready`, `/metrics`, and discovery) are not bearer-protected and receive the body cap. Invalid, negative, or conflicting `Content-Length` returns `400 VALIDATION_ERROR` (`"Invalid Content-Length header"`). No request body or content is logged. Worst-case `write_memory` JSON-RPC call is ~96,242 escaped bytes (34,830 bytes headroom); the MCP SDK protocol envelope is not bounded in this repo, so larger requests receive `413`.

## Audit durability boundary

Audit emission is asynchronous and fire-and-forget. When `IBEX_MCP_CLICKHOUSE_URL` is empty, the default `LoggingAuditSink` records metadata in logs only; it does **not** guarantee durable `ibex.mcp_tool_calls` rows. When the URL is configured, the ClickHouse HTTP sink writes to the provisioned table/migration, but a full queue can drop events and sink failures are observable rather than a durability guarantee. Treat audit evidence as incomplete unless the configured sink, retention, and restore path are verified.

## Configuration and production rules

| Variable | Purpose |
| --- | --- |
| `IBEX_AUTH_GRPC_ADDR` | AuthService target |
| `IBEX_MEMORY_HTTP_URL` | Memory service origin |
| `IBEX_MCP_MAX_REQUEST_BODY_BYTES` | Whole HTTP request body cap for `/mcp`; default 131072 (128 KiB), enforced before parsing |
| `IBEX_MCP_DOCS_BASE_URL` | Base URL for `413` error `docs_url` links; default `https://docs.ibexharness.com` |
| `IBEX_MCP_REDIS_URL` / `IBEX_MCP_RATE_LIMIT_RPM` | Org rate limiting; Redis is required in staging/production |
| `IBEX_AUTH_GRPC_CA_FILE` | AuthService gRPC CA bundle; required in staging/production (ADR-0097 §4) |
| `IBEX_MCP_CLICKHOUSE_URL` | Optional durable audit sink |
| `IBEX_MCP_TRANSPORT` / `IBEX_MCP_ALLOW_STDIO` | Local transport selection; never enable stdio in production |
| `IBEX_MCP_ALLOWED_HOSTS` | Comma-separated Host allow-list for DNS-rebinding protection (`host`, `host:port`, or wildcard port `host:*`); alias `IBEX_MCP_ALLOWED_HOSTS_CSV`; empty outside development rejects `/mcp` with 421 |
| `IBEX_MCP_ALLOWED_ORIGINS` | Comma-separated Origin allow-list for DNS-rebinding protection; alias `IBEX_MCP_ALLOWED_ORIGINS_CSV`; outside development, a nonempty `Origin` must match an entry (empty rejects with 403; no or empty `Origin` passes) |

Outside development the transport enables SDK DNS-rebinding protection. A configured `IBEX_MCP_ALLOWED_HOSTS` allow-list accepts requests whose `Host` matches an entry and rejects a missing or unknown `Host` with HTTP 421. The default is empty and fail-closed: an unconfigured protected deployment rejects `/mcp` with 421, and no default host is guessed because ADR-0097 selects `v1-single-node` as the one supported profile with MCP memory optional/default-off, and that profile does not launch or configure `mcp-memory`, so it defines no deployment Host to derive a default from. While protection is enabled, requests with no `Origin` header or an empty `Origin` value pass the Origin check, while any nonempty `Origin` must match `IBEX_MCP_ALLOWED_ORIGINS`; an empty list rejects a nonempty/unlisted `Origin` with HTTP 403. For POST requests the SDK checks `Content-Type: application/json` before Host/Origin validation (missing or invalid returns HTTP 400), so Host 421 and Origin 403 apply only after that check passes; GET/non-POST requests have no Content-Type precheck. Development sets `allow_test_hosts=True`, which disables DNS-rebinding protection entirely, so the Host/Origin allow-lists are not enforced in development (the separate startup rule still requires a loopback `IBEX_MCP_HOST` for HTTP development runs). Bearer authentication runs before transport `Host` validation, so unauthenticated requests fail auth first. Only the raw `Host` header is checked; `X-Forwarded-Host` is not trusted.

`IBEX_ENV` accepts only `development`, `staging`, or `production`; unknown values fail startup.
`IBEX_ENV=development` is refused for `streamable_http` when `IBEX_MCP_HOST` is not loopback: the image
defaults that host to `0.0.0.0`, so a container must set `IBEX_ENV=staging` or `production`. **Both**
protected profiles also require `IBEX_MCP_REDIS_URL` and `IBEX_AUTH_GRPC_CA_FILE`; neither is optional
for staging. Bind `127.0.0.1`, `::1` or `localhost` for a local development run; `stdio` has no HTTP
bind and is unaffected. The check validates `IBEX_MCP_HOST`; the image entrypoint binds exactly that
value. A manual `uvicorn --host` argument is outside the check and must stay loopback for a
development run.

Production discovery/resource URLs must be public HTTPS, non-loopback, and bound to an approved origin. Do not infer OAuth authorization-server support from the discovery document.

## Local run and tests

```bash
cd services/mcp-memory
uv sync --frozen --extra dev
IBEX_AUTH_GRPC_ADDR=127.0.0.1:9091 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8090

# from repository root
make test-mcp-memory
bash infra/scripts/mcp-memory-test-ci.sh
make test-clickhouse-migrate
```

See [ADR-0050](../../engineering/adr/0050-mcp-server-skeleton.md). The service is not an OAuth authorization server and does not provide per-agent rate limits.
