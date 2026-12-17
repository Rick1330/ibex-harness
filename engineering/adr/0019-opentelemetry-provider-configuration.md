---
title: "ADR-0019: OpenTelemetry provider configuration (Phase 1)"
description: "Architecture decision record 0019."
adrId: "0019"
status: "Accepted"
date: "2026-06-07"
authors: "IBEX Harness team"
---

::decision-banner{status="Accepted" date="2026-06-07" id="0019"}
::

# ADR-0019: OpenTelemetry provider configuration (Phase 1)

- **Status:** Accepted
- **Date:** 2026-06-07
- **Authors:** IBEX Harness team

## Context

M1.3.3 delivered `packages/logger` with `trace_id` from `trace.SpanFromContext`, but no tracer provider was initialized — `trace_id` was always empty. ADR-0017 reserved synthetic `X-Trace-ID` (UUID v4) until OTel spans exist.

Phase 1 requires distributed tracing infrastructure without mandating a running Jaeger/Tempo collector. CI must assert spans via in-process recorders.

## Decision

### 1) Shared package `packages/telemetry`

Both `services/auth` and `services/proxy` initialize OTel via `telemetry.Init(ctx, cfg)` in `main.go`:

- `TracerProvider` and `MeterProvider` configured once at startup
- Global propagator: W3C `tracecontext` + `baggage`
- Tracers obtained via `providers.TracerProvider.Tracer("ibex-<service>")` — no `otel.Tracer()` in service code (`AGENTS.md`)

SDK: `go.opentelemetry.io/otel` v1.x (pinned in `go.mod`).

### 2) Resource attributes

Every span carries resource attributes:

| Attribute | Source |
| --- | --- |
| `service.name` | `OTEL_SERVICE_NAME` (fallback `IBEX_SERVICE_NAME`) |
| `service.version` | `OTEL_SERVICE_VERSION` (default `dev`) |
| `deployment.environment` | `OTEL_DEPLOYMENT_ENVIRONMENT` (fallback `IBEX_ENV`, default `development`) |

### 3) Exporter selection

| Condition | Behaviour |
| --- | --- |
| `https://host:port[/path]` | OTLP gRPC batch exporter over TLS; endpoint normalizes to `host:port` |
| `http://host:port[/path]` or schemeless `host:port` | OTLP gRPC batch exporter over cleartext; endpoint normalizes to `host:port` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` empty | No exporter — spans created for context propagation only (development/CI) |
| Missing host or port, invalid port, malformed URL, userinfo, or non-`http(s)` scheme | `ConfigFromEnv` returns an error instead of stripping the scheme or falling back to cleartext (port is required in every supported form) |

Phase 1 does not require an external collector. Unit tests use `sdktrace/tracetest` in-memory exporter.

### 4) Sampling

Phase 1 uses `ParentBased(TraceIDRatioBased(OTEL_SAMPLE_RATIO))` with default ratio `0.01`.

Unconditional error-priority **export** sampling (100% of 5xx traces) requires tail-based sampling at the collector — deferred to Phase 2 per milestone non-goals. HTTP span middleware sets span status `ERROR` on HTTP status ≥ 500 on sampled spans.

### 5) HTTP span middleware

`telemetry.SpanMiddleware(tracer)` creates server spans named `{method} {route_template}` (e.g. `POST /v1/chat/completions`). Route template from `http.Request.Pattern` (Go 1.22+ ServeMux), never raw URL paths.

Attributes: `http.method`, `http.route`, `http.status_code`, `http.request_content_length`, `ibex.request_id`.

Middleware order (proxy):

```text
metrics → RequestContext → Span → ResponseHeaders → logging → mux
```

Protected route auth middleware runs inside mux after span creation.

### 6) gRPC client trace propagation

Proxy auth gRPC client uses `otelgrpc.UnaryClientInterceptor()` chained after `RequestIDUnaryInterceptor`. Auth gRPC server interceptors are out of scope until auth gains a full server test suite.

### 7) Synthetic trace ID retired (ADR-0017 amendment)

`RequestContextMiddleware` no longer generates synthetic UUID v4 trace IDs. `X-Trace-ID` response header is set from OTel `SpanContext.TraceID()` after span middleware runs.

Request ID (`packages/reqid`) remains the internal log correlation token.

### 8) Shutdown

`providers.Shutdown` is registered **first** on `packages/shutdown.Coordinator` (ADR-0018) to flush OTLP exporters before HTTP/gRPC drain.

## Environment variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `OTEL_SERVICE_NAME` | Yes* | `IBEX_SERVICE_NAME` | Resource `service.name` |
| `OTEL_SERVICE_VERSION` | No | `dev` | Resource `service.version` |
| `OTEL_DEPLOYMENT_ENVIRONMENT` | No | `IBEX_ENV` or `development` | Resource `deployment.environment` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | (empty — noop) | `https://host:port[/path]`, `http://host:port[/path]`, or schemeless `host:port` (port required); scheme selects TLS or cleartext |
| `OTEL_EXPORTER_OTLP_INSECURE` | No | not consulted for transport | Accepted by the OTel reader but cannot downgrade `https://` or upgrade `http://`/schemeless |
| `OTEL_EXPORTER_OTLP_TRACES_INSECURE` | No | not consulted for transport | Trace-specific form; same scheme-authoritative behavior |
| `OTEL_EXPORTER_OTLP_CERTIFICATE` | No | system roots | PEM CA bundle used to verify an `https://` collector |
| `OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE` | No | `OTEL_EXPORTER_OTLP_CERTIFICATE` | Trace-specific CA bundle; takes precedence when set |
| `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE` | No | (none) | PEM client certificate for mTLS; requires the paired key |
| `OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE` | No | `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE` | Trace-specific client certificate; takes precedence when set |
| `OTEL_EXPORTER_OTLP_CLIENT_KEY` | No | (none) | PEM private key paired with the client certificate |
| `OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY` | No | `OTEL_EXPORTER_OTLP_CLIENT_KEY` | Trace-specific client key; takes precedence when set |
| `OTEL_SAMPLE_RATIO` | No | `0.01` | Root span sampling ratio |

\*Required directly or via `IBEX_SERVICE_NAME` fallback.

## Exporter transport and TLS

The endpoint scheme is authoritative for the Go exporter, matching the worker
and memory exporters' use of the scheme to select transport:

- `https://` selects TLS. The client verifies the collector against system roots
  by default or a configured CA bundle and sets a minimum of TLS 1.2. Optional
  client certificates provide mTLS.
- `http://` and schemeless endpoints select cleartext, preserving local and
  development collector setups.
- `OTEL_EXPORTER_OTLP_INSECURE` and `OTEL_EXPORTER_OTLP_TRACES_INSECURE` do not
  change the transport in either direction. The exporter passes explicit
  `WithTLSCredentials` for `https://` and explicit insecure dial credentials for
  cleartext, so environment-derived certificate credentials cannot upgrade an
  `http://`/schemeless endpoint and environment insecure flags cannot downgrade
  an `https://` endpoint.
- Certificate variables follow standard trace-specific precedence: for each of
  CA, client certificate, and client key, the `..._TRACES_...` variable wins over
  the generic variable when set. Client certificate and key must be configured
  as a pair.
- Certificate configuration is fail-closed in `ConfigFromEnv`: an unreadable,
  empty, or malformed CA/client certificate/key file, an incomplete pair, or a
  mismatched pair returns an error even when the endpoint is cleartext or empty.
  The exporter revalidates when constructing TLS credentials and returns an
  error rather than downgrading to cleartext.
- Local loopback transport tests in `packages/telemetry` prove `https://` uses
  TLS and `http://`/schemeless remains cleartext, including with certificate
  environment variables and `INSECURE` flags set on the opposite intent.

## Consequences

### Positive

- `packages/logger` `trace_id` populated on every HTTP request
- W3C `traceparent` propagation to auth gRPC calls from proxy
- No external collector required for CI or local dev
- M1.3.2 Prometheus migration can adopt initialized meter provider

### Negative

- 99% of successful requests not exported at default sampling (by design)
- Auth HTTP spans lack `ibex.request_id` until auth gains reqid middleware

## References

- [Milestone 1.3.1](/roadmap)
- [ADR-0017](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0017-request-id-strategy.md)
- [ADR-0018](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0018-graceful-shutdown.md)
- `AGENTS.md`
