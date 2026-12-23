# `packages/telemetry`

OpenTelemetry provider initialization and HTTP span/metric middleware.

## Contract and ownership

This is a shared package, not a deployable process. Consumers must preserve its tenant, authorization, error, and fail-closed boundaries; do not copy security-sensitive helpers into a service. Current implementation entry points include `attr_test_helpers_test.go`, `config.go`, `env.go`, `env_test.go`, `exporter.go`, `exporter_test.go`, `exporter_transport_test.go`, `tls.go`, `tls_test.go`.

Status is **implemented in this repository** when source and tests are present; this README does not claim hosted production readiness. Changes that alter a cross-service contract require an ADR, consumer updates, and negative/tenant-isolation tests.

## Exporter transport

`ConfigFromEnv` preserves the endpoint scheme intent:

- `https://host:port[/path]` normalizes to `host:port` with `Config.OTLPTLS = true` and exports over TLS (system roots or configured CA, minimum TLS 1.2, optional client certificate/key pair).
- `http://host:port[/path]` and schemeless `host:port` normalize to `host:port` and export cleartext; empty leaves the no-op exporter.
- Port is required in every supported form; malformed endpoints, missing host or port, invalid ports, URL userinfo, and non-`http(s)` schemes return an error from `ConfigFromEnv`.

Certificate files use `OTEL_EXPORTER_OTLP_CERTIFICATE`, `OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE`, and `OTEL_EXPORTER_OTLP_CLIENT_KEY`, with trace-specific `..._TRACES_...` variables taking precedence per variable. Unreadable, empty, malformed, or incomplete/mismatched certificate configuration fails closed in `ConfigFromEnv` even for cleartext or empty endpoints. `OTEL_EXPORTER_OTLP_INSECURE` and `OTEL_EXPORTER_OTLP_TRACES_INSECURE` do not override the scheme; the exporter passes explicit credentials so environment certificate variables cannot upgrade a cleartext endpoint and environment insecure flags cannot downgrade a TLS endpoint.

## Verification

From the repository root:

```bash
go test ./packages/telemetry/...
```

If this package has no direct Go test files, run the owning service’s prescribed test target and keep the package contract covered by a consumer test.
