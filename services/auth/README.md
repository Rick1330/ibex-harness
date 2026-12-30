# Auth service

Go service for IBEX Harness authentication. Exposes HTTP health/metrics and gRPC `AuthService` ([ADR-0006](../../engineering/adr/0006-auth-proto-contract.md), [ADR-0007](../../engineering/adr/0007-auth-token-validation.md), [ADR-0009](../../engineering/adr/0009-permission-bitmap.md)).

## Endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /health` | Liveness — `{"status":"ok","checks":{}}` ([ADR-0022](../../engineering/adr/0022-health-check-contract.md)) |
| `GET /ready` | Readiness — critical: `postgres` (`SELECT 1`), `grpc` (TCP) |
| `GET /metrics` | Prometheus text metrics |
| gRPC `ValidateToken` | Internal token validation (does not authenticate callers). **Private-network only** — outside `development` the listener serves TLS 1.2+ with a per-install CA (`IBEX_AUTH_GRPC_TLS_CERT_FILE` / `_KEY_FILE`), without client certificates. Operator-session lifecycle RPCs require per-org, purpose-bound service credentials from `ibex_core.service_credentials` (SHA-256 digests; [ADR-0103](../../engineering/adr/0103-per-org-service-credentials.md)); Auth reads no static service token values. `IBEX_AUTH_VALIDATE_RPM` is a per-proxy-host aggregate cap when `REDIS_URL` is set (disabled when Redis is empty); it is **not** client-facing internet rate limiting. Constant-cost miss path. |
| gRPC `ValidateAgent` | Checks `agent_id` belongs to token `org_id` and is active (called by proxy after `ValidateToken`) |
| gRPC `CreateToken` / `RevokeToken` / `ListTokens` | PAT lifecycle (caller bearer required) |
| gRPC `CreateProviderCredential` / `GetProviderCredential` / `DeleteProviderCredential` / `ListProviderCredentials` | Organization-scoped BYO-provider credential lifecycle; secrets are sealed at rest and responses expose metadata, not plaintext |
| Operator session/TOTP methods | Session issuance/refresh/logout and TOTP primitives owned by AuthService; API/Console integration remains a separate readiness gate |
| gRPC `CreateSessionStepUpToken` | Session-bound step-up issuance: requires the per-org `auth_lifecycle` service credential and `x-ibex-expected-org`, validates the operator access session with live revocation, verifies TOTP against confirmed enrollment, and returns an existing step-up JWT bound to the session. PAT callers are refused ([ADR-0107](../../engineering/adr/0107-console-agent-lifecycle-mutations.md)) |
| gRPC `IssuePolicySnapshot` | Mints an RS256 `policy-snapshot.v1` envelope binding caller org/subject, selected agent, permissions, epoch, and issue/expiry times (GAP-002); fails closed with `FailedPrecondition` when `IBEX_AUTH_POLICY_SIGNING_KEY_PEM` is unset. The proxy verifies the envelope and forwards it unchanged to context assembly, which independently verifies it in protected profiles against the same generated public key set (`policy_public_keys.json`; no second keyset) and binds the principal fields (ADR-0102) |

## Configuration

See [.env.example](.env.example) and [ENVIRONMENT_VARIABLES.md](../../engineering/ENVIRONMENT_VARIABLES.md) §10.

| Variable | Required | Default |
| --- | --- | --- |
| `IBEX_ENV` | Yes (no loader default) | — |
| `POSTGRES_DSN` | Yes | — |
| `IBEX_AUTH_GRPC_TLS_CERT_FILE` / `IBEX_AUTH_GRPC_TLS_KEY_FILE` | Outside `development` | — (plaintext only in `development`) |
| `REDIS_URL` | No | empty (disables revoke pub/sub + ValidateToken RPM) |
| `IBEX_AUTH_VALIDATE_RPM` | No | `6000` (per proxy-host aggregate) |
| `IBEX_AUTH_POLICY_SIGNING_KEY_PEM` | Outside development | empty (issuance fails closed) |
| `IBEX_AUTH_POLICY_SIGNING_KEY_ID` | No | `v1` |
| `IBEX_AUTH_POLICY_EPOCH` | No | `1` |
| `IBEX_PORT` | No | `8081` |
| `IBEX_GRPC_PORT` | No | `9091` |
| `IBEX_ARGON2_*` | No | see docs |

Provider credentials are implemented in the proto, gRPC handler, service, repository, Python authclient, and API facade. They require the configured master key/sealing provider, caller authorization, and tenant ownership. The proxy/API must never return plaintext credentials; retrieve only non-secret metadata after authorization. The policy-signing public key set is consumed by both the proxy (`IBEX_PROXY_POLICY_PUBLIC_KEYS`/`_FILE`) and context assembly (`IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE`, same generated `policy_public_keys.json`, no live key-revocation propagation). Full env registry: [ENVIRONMENT_VARIABLES.md](../../engineering/ENVIRONMENT_VARIABLES.md).

## Testing

```bash
# Unit (no infra)
go test ./services/auth/...

# Integration (Postgres; covered by CI auth-validate-smoke)
# Includes peer ValidateToken RPM + oversized PAT guards via miniredis/Postgres.
make compose-test-up
go test -tags=integration ./services/auth/...
```

There is no dedicated compose E2E workflow for ValidateToken RPM: merge gates already run the integration suite above. Live compose smoke remains `make e2e-wave2b-token-fks` / `make dev-smoke` (make-only, not CI).

## Run locally

From repository root:

```bash
make compose-dev-up
make db-migrate
make proto-gen

IBEX_ENV=development IBEX_PORT=8081 IBEX_GRPC_PORT=9091 \
  POSTGRES_DSN=postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable \
  go run ./services/auth/cmd/auth
```

**Windows (PowerShell)** — use `$env:` instead of bash `VAR=value cmd` (no `\` line continuation).
Set `$RepoRoot` to your clone path first:

```powershell
$RepoRoot = 'C:\path\to\ibex-harness'   # set to your clone
Set-Location $RepoRoot
make compose-dev-up
make db-migrate
make proto-gen
$env:IBEX_ENV = "development"
$env:POSTGRES_DSN = "postgres://ibex:ibex@localhost:5432/ibex?sslmode=disable"
$env:IBEX_GRPC_PORT = "9091"
go run ./services/auth/cmd/auth
```

## gRPC examples (grpcurl)

These examples use `-plaintext`, so they apply only to `IBEX_ENV=development`. Against a TLS listener use `-cacert ca.crt` with the target named in the certificate SAN (`auth` in the Compose profile).

**ValidateToken** (no authorization metadata):

```bash
grpcurl -plaintext \
  -d '{"access_token":"ibex_pat_<uuid>_<secret>"}' \
  localhost:9091 ibex.auth.v1.AuthService/ValidateToken
```

**CreateToken** (requires caller PAT with `TokenCreate`; requested permissions must be a
subset of the caller bitmap; optional `agent_id` / `user_id` must belong to `org_id`):

```bash
grpcurl -plaintext \
  -H "authorization: Bearer ibex_pat_<admin-uuid>_<secret>" \
  -d '{"org_id":"<org-uuid>","name":"dev-pat","type":1,"permissions":23}' \
  localhost:9091 ibex.auth.v1.AuthService/CreateToken
```

Store the returned `plaintext` immediately; it cannot be retrieved again.

**RevokeToken**:

```bash
grpcurl -plaintext \
  -H "authorization: Bearer ibex_pat_<admin-uuid>_<secret>" \
  -d '{"org_id":"<org-uuid>","token_id":"<token-uuid>"}' \
  localhost:9091 ibex.auth.v1.AuthService/RevokeToken
```

## TOTP enrollment CLI

Step-up requires a confirmed TOTP enrollment. There is no Console or public API enrollment route;
use the internal CLI (`services/auth/cmd/totp-enroll`):

### Before you start

`begin` and `confirm` call Auth over gRPC, so Auth must be running with:

- `IBEX_AUTH_TOTP_ENABLED=true`; otherwise `begin` returns `FailedPrecondition` (`totp disabled`);
- a valid `IBEX_CREDENTIALS_MASTER_KEY` (base64 of 32 bytes; optional `IBEX_CREDENTIALS_MASTER_KEY_ID`,
  default `v1`); otherwise `begin` returns `totp not ready`;
- session JWT signing configured (`JWT_PRIVATE_KEY_FILE` or `JWT_PRIVATE_KEY_PEM`, plus the issuer/audience);
- `REDIS_URL`, required when TOTP is enabled for the shared attempt gate that enrollment and step-up rely on;
- the gRPC TLS cert/key (`IBEX_AUTH_GRPC_TLS_CERT_FILE` / `IBEX_AUTH_GRPC_TLS_KEY_FILE`) outside `development`.

```bash
# Begin: writes the otpauth:// URI to a 0600 file and prints only the path.
go run ./services/auth/cmd/totp-enroll begin \
  -addr auth:9091 -ca-file /path/to/ca.crt \
  -pat-file /run/ibex/operator.pat -org-id <org-uuid> -user-id <user-uuid> \
  -out /run/ibex/totp-enroll.uri

# Confirm: read the 6-digit code from stdin (or -code-file), never argv.
read -rs -p 'TOTP code: ' code && printf '%s\n' "$code" | go run ./services/auth/cmd/totp-enroll confirm \
  -addr auth:9091 -ca-file /path/to/ca.crt \
  -pat-file /run/ibex/operator.pat -org-id <org-uuid> -user-id <user-uuid>
unset code
```

The PAT file (and `-code-file`, if used) must be a restricted regular file with no group/world
permissions. `-org-id` and `-user-id` must match the PAT owner. `-cert-file`/`-key-file` add client
mTLS; `-insecure` is an explicit development-only plaintext option. The CLI never logs the PAT, TOTP
code, or `otpauth://` URI.

## Tests

```bash
make proto-gen
go test ./services/auth/...
go test -tags=integration ./services/auth/...
```

Integration tests use `POSTGRES_TEST_DSN` (default port 5433 test compose) or the same DSN as dev on port 5432 in CI.

## Docker

```bash
docker build -f services/auth/Dockerfile .
```
