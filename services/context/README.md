# IBEX Context assembly service

Python context-assembly library and gRPC service for Phase 3.5. The current implementation covers budget calculation, parallel directive/hot/cold retrieval, scoring, bounded packing, safe formatting, and degradation. Every RPC now requires a caller service token ([ADR-0096](../../engineering/adr/0096-context-grpc-caller-authentication.md)), and protected profiles additionally verify the AuthService-signed `policy-snapshot.v1` envelope ([ADR-0102](../../engineering/adr/0102-principal-context-policy-snapshot-binding.md)). The service is still a plaintext, loopback-only gRPC process: it has a Dockerfile, an image build/publish job, and a loopback-bound `context` service in `v1-single-node` (ADR-0097), but no Helm template, and it is not itself a deployment profile.

## Caller authentication (ADR-0096, signed binding ADR-0102)

| Control | Behaviour |
| --- | --- |
| Caller token | Every RPC requires exactly one `x-ibex-context-service-token` metadata entry matching `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` (`hmac.compare_digest` after a length check). Missing, duplicate, or mismatched → `UNAUTHENTICATED` with a constant message. Enforced by the registered handler wrapper and by every servicer method. |
| Principal | `principal_context` is required: `authority == "AuthService"`, canonical `org_id`/`agent_id` UUIDs, a bounded `principal_id`, `issued_at` within ±30 s, and an `expires_at` that is optional — validated as non-stale only when the field is present. Otherwise → `UNAUTHENTICATED`. |
| Policy snapshot (protected profiles) | `AssembleContextRequest.policy_snapshot` (field 14) must be present in staging/production. Context independently verifies the exact proxy-forwarded AuthService `policy-snapshot.v1` envelope (RS256, JCS-canonical payload, digest, key id, revoked ids, minimum epoch, org/agent binding, freshness) using `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE`, `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`, and `IBEX_CONTEXT_POLICY_MIN_EPOCH >= 1`. Missing or invalid proof → `UNAUTHENTICATED` before Redis or memory. It also binds `authz_snapshot_id`, `authz_snapshot_digest`, and `permissions` to the claims, plus user `principal_id == subject_id` or service `token_id == subject_id` and `principal_id == agent_id`; `principal_type`/`principal_id`/`token_id` are caller-declared unsigned binding inputs and only the signed subject binds them. Development with keys verifies identically; development without keys keeps the legacy unsigned compatibility path. |
| Selector binding | Request `org_id`/`agent_id` remain selectors only and must equal the principal; a mismatch is `PERMISSION_DENIED` before any Redis or memory call. |
| Derived authority | The directive key and the memory-hit tenant check use the principal, never the caller-supplied selectors. |
| Memory hits | Every hit from the memory service must carry the principal's `org_id` and `agent_id`. One foreign hit fails that retrieval branch with `memory_tenant_mismatch`, logged by `memory_id` only; nothing from the branch is packed. |
| Startup | The server requires an explicit `IBEX_ENV` (`development`, `staging`, or `production`; missing/empty/unknown is rejected), refuses to start without a token (32–512 characters of `[A-Za-z0-9_-]`), refuses a token equal to `IBEX_CONTEXT_MEMORY_API_TOKEN` or any token in `IBEX_CONTEXT_MEMORY_CREDENTIALS`, validates the credentials map and served-scope declaration strictly (including rejecting a map key outside `IBEX_CONTEXT_SERVED_SCOPES`), and refuses any bind that is not a loopback IP literal (`127.0.0.1` or `::1`). Hostnames are rejected, not resolved: the guard and gRPC would otherwise look the name up twice, and the second lookup could return a non-loopback address. Staging/production additionally fail startup without policy public keys and a minimum epoch >= 1. |
| Port sharing | `grpc.so_reuseport` is disabled, so a same-UID process cannot share the listening port and capture the token. |

`SearchMemories` and `RecordMemoryFeedback` authenticate first: without a token they return `UNAUTHENTICATED`, and with a valid token they still return `UNIMPLEMENTED` (ADR-0038).

**Claim boundary.** This closes **unauthenticated reachability** and, in protected profiles, cryptographically binds the principal to the AuthService-signed policy snapshot and the proxy-verified claims. It is **not** per-user authentication: the service token is still a shared secret, `PrincipalContext` itself remains unsigned (only the fields bound by the signed envelope gain authority), and tenant isolation remains a proxy-side property. There is no TLS, no per-user token validation, no live revocation propagation, and a valid snapshot can be replayed within its freshness window; revocation/epoch configuration is read at startup and requires recreating both proxy and context. The shared caller token, policy server, and unsigned correlation fields keep their existing compatibility rules. Owner D6 decision, completion-matrix/ledger promotion, and S08 guard limits remain separate/open.

**Memory credential selection.** Context selects the exact `(org_id, agent_id)` token from `IBEX_CONTEXT_MEMORY_CREDENTIALS`. A non-empty map is exact-key-only: a miss never falls back to the legacy `IBEX_CONTEXT_MEMORY_API_TOKEN`, which is used only when the map is empty or absent. `IBEX_CONTEXT_SERVED_SCOPES` declares the exact `(org_id, agent_id)` pairs this process serves: unset defaults to the configured map keys (or legacy compatibility for every pair when the map is empty), while an explicit non-empty scope requires every map key to be inside it (startup rejects a map key outside the scope) and restricts a legacy token to its listed pairs; an explicit `[]` is refused at startup. A pair outside the served scope fails before credential lookup or HTTP with the same `MemoryCredentialUnavailable`/`memory_credential_unavailable` outcome as a missing credential, so it is not an existence oracle. Memory remains the authority: it derives the tenant from the validated bearer, refuses an `X-Ibex-Org-Id` mismatch with 403, and refuses an agent-bound token used for a different agent. A compromised context process still holds the credentials configured for it; per-credential selection and served scopes limit each token and process to its declared pairs but are not workload isolation.

**DB credential source (ADR-0108).** With `IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db`, context resolves each `(org_id, agent_id)` token from the sealed `ibex_core.agent_memory_credentials` row via `ibex_core.lookup_agent_memory_credential` as the `ibex_context` capability login, unwraps the DEK, and opens the PAT with `IBEX_MEMORY_CREDENTIAL_KEY`. The pool is started at process startup (the login is asserted to be `ibex_context`, not owner, not superuser; a failure fails startup before serving) and closed on shutdown. Each hot/cold branch resolves once, bounded by its branch deadline; no cross-request token cache is kept. A miss, capability failure, key-id mismatch, or decrypt error maps to the same `MemoryCredentialUnavailable`/`memory_credential_unavailable` outcome with no env/legacy fallback, and errors never carry the key, DSN, ciphertext, or token.

## Current components

- `app/budget.py` — model-capability catalog, token budget and character/rune estimate (not exact tokenizer counts).
- `app/retrieval.py` — three-branch fail-open retrieval: directive Redis plus hot/cold memory HTTP.
- `app/packer.py` / `app/scoring.py` — bounded DP knapsack with greedy fallback and interim similarity/confidence scoring.
- `app/formatter.py` — deterministic ordering and escaped nonce-delimited memory serialization.
- `app/assemble.py` — retrieve → budget → score → pack → format (`L0–L2`); `AssemblyResult.tokens_used` reports the complete total: directive + recent messages + tool schemas + fixed formatter overhead + packed memory, each counted once.
- `app/policy_snapshot.py` / `app/principal.py` — `policy-snapshot.v1` verification (JCS payload, digest, RS256 signature, key set, revoked ids, epoch, freshness) and signed principal binding.
- `app/server.py` — gRPC `AssembleContext`; `SearchMemories` and `RecordMemoryFeedback` intentionally return `UNIMPLEMENTED`.

## Runtime settings

| Setting | Meaning |
| --- | --- |
| `IBEX_ENV` | Explicit deployment profile (`development`, `staging`, or `production`); missing/empty/unknown fails startup. Staging/production require policy keys and minimum epoch >= 1 and require every request proof |
| `IBEX_CONTEXT_TIMEOUT` | Overall retrieval budget; default 45 ms |
| `IBEX_CONTEXT_DEADLINE_MS` | gRPC deadline; default 40 ms |
| `IBEX_CONTEXT_GRPC_SERVICE_TOKEN` | Shared caller token required on every RPC; 32–512 characters of `[A-Za-z0-9_-]`; secret, never logged |
| `IBEX_CONTEXT_GRPC_ADDR` | Bind address; must be a loopback IP literal (`127.0.0.1` or `::1`) or the server refuses to start |
| `IBEX_CONTEXT_POLICY_PUBLIC_KEYS` / `IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE` | Policy-snapshot public key set JSON (inline wins over file); same generated `policy_public_keys.json` the proxy uses. Optional in development without keys; required in staging/production; invalid or unreadable file fails startup |
| `IBEX_CONTEXT_POLICY_MIN_EPOCH` | Minimum accepted policy-snapshot epoch; default 0; staging/production require an explicit floor >= 1 |
| `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS` | Comma-separated revoked policy-signing key ids rejected before key lookup; requires keys configured; read at startup only |
| `IBEX_CONTEXT_MEMORY_BASE_URL` / `IBEX_CONTEXT_MEMORY_API_TOKEN` | Memory service origin and server-side token (aliases `MEMORY_BASE_URL` / `MEMORY_API_TOKEN`) |
| `IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE` | Memory credential source: `env` (default; env map or legacy token below) or `db` (sealed rows from `ibex_core.lookup_agent_memory_credential` as the `ibex_context` capability login). Any other value fails startup. In `db` mode non-empty `IBEX_CONTEXT_MEMORY_CREDENTIALS` and `IBEX_CONTEXT_MEMORY_API_TOKEN` are refused, startup requires `IBEX_CONTEXT_DATABASE_URL` and a valid `IBEX_MEMORY_CREDENTIAL_KEY`/`IBEX_MEMORY_CREDENTIAL_KEY_ID`, and an unset `IBEX_CONTEXT_SERVED_SCOPES` is unrestricted over active DB rows |
| `IBEX_CONTEXT_DATABASE_URL` | PostgreSQL URL for the `ibex_context` capability login used only when the credential source is `db`; secret, never logged |
| `IBEX_MEMORY_CREDENTIAL_KEY` / `IBEX_MEMORY_CREDENTIAL_KEY_ID` | Base64 32-byte master key that opens sealed per-agent memory credentials and the key id matched against the row (default `v1`, no key ring); key is secret and never logged |
| `IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS` | Per-lookup wall clock for the DB resolver (pool checkout + query + decrypt); default 250 ms |
| `IBEX_CONTEXT_MEMORY_CREDENTIALS` | Optional strict JSON list of exact per-org/per-agent memory tokens (`[{"org_id","agent_id","token"}]`). A non-empty map is exact-key-only: a missing pair never falls back to the legacy token and fails locally with branch detail `memory_credential_unavailable`; the legacy token is used only when the map is empty (ADR-0103 / #1148) |
| `IBEX_CONTEXT_SERVED_SCOPES` | Optional strict JSON list of served pairs (`[{"org_id","agent_id"}]`, canonical UUIDs, max 256, no duplicates, explicit `[]` refused). Unset defaults to the configured credential-map keys, or unrestricted legacy mode when the map is empty (and unrestricted over active DB rows in `db` mode). An explicit list requires every configured map key to be inside it (a map key outside the scope fails startup) and restricts a legacy token to its listed pairs. Out-of-scope requests fail before HTTP with the same `memory_credential_unavailable` outcome as a missing credential; the scope gate runs before any DB lookup (P2) |
| Redis directive settings | Directive lookup and hot-cache branch |

`retrieval_wall_ms = min(timeout_ms, deadline_ms)`. Branches degrade independently; a timeout must not silently cross tenant boundaries or invent memory content.

Per-agent memory tokens are issued by the bootstrap-managed flow (`infra/scripts/gen-v1-memory-credential.sh` plus
`IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`), which stores a `memory-agent-service` service token per `(org_id, agent_id)`
and — when `IBEX_MEMORY_CREDENTIAL_KEY` is configured — seals it into `ibex_core.agent_memory_credentials` (ADR-0108).
The v1 profile runs context with `IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db`, so context resolves the exact sealed
`(org_id, agent_id)` row from the database and needs no token map. The `IBEX_CONTEXT_MEMORY_CREDENTIALS` map is
legacy `env` mode only (refused in `db` mode); in `env` mode it still resolves exactly that map without requiring the
rows to have been written by bootstrap.

## Local run

```bash
# from repository root
bash infra/scripts/context-proto-gen.sh
bash infra/scripts/context-uv-sync.sh

# Shared caller token for both sides; it must differ from the memory token.
export IBEX_CONTEXT_GRPC_SERVICE_TOKEN="$(openssl rand -hex 32)"

# Memory service origin plus its own bearer (required by the server runtime).
export IBEX_CONTEXT_MEMORY_BASE_URL=http://127.0.0.1:8005
export IBEX_CONTEXT_MEMORY_API_TOKEN="<memory-service-token>"
# Optional multi-org/multi-agent lookup (ADR-0103):
# export IBEX_CONTEXT_MEMORY_CREDENTIALS='[{"org_id":"...","agent_id":"...","token":"ibex_pat_..."}]'
# Or DB-backed sealed credential lookup (ADR-0108) instead of env tokens. In db
# mode a legacy token or credential map is refused at startup, so unset them
# before exporting the db variables:
# unset IBEX_CONTEXT_MEMORY_API_TOKEN MEMORY_API_TOKEN IBEX_CONTEXT_MEMORY_CREDENTIALS
# export IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db
# export IBEX_CONTEXT_DATABASE_URL='postgresql://ibex_context:<password>@127.0.0.1:5432/ibex'
# export IBEX_MEMORY_CREDENTIAL_KEY='<base64 32-byte key>'
# export IBEX_MEMORY_CREDENTIAL_KEY_ID=v1

PYTHONPATH=packages/proto/gen/python \
IBEX_ENV=development \
IBEX_CONTEXT_GRPC_ADDR=127.0.0.1:9092 \
  services/context/.venv/bin/python -m app
```

`IBEX_ENV=development` is required at startup. With no policy keys configured, local development keeps the legacy unsigned principal path; to exercise signed-snapshot verification locally, configure the generated keyset on every hop: AuthService with `IBEX_AUTH_POLICY_SIGNING_KEY_FILE` (or `_PEM`), the proxy with `IBEX_PROXY_POLICY_PUBLIC_KEYS_FILE`, and Context with `IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE` (or inline `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`), `IBEX_CONTEXT_POLICY_MIN_EPOCH`, and optionally `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`. Without the proxy verifier the proxy sends no envelope, so a keyed Context rejects every signed assembly (the chat path falls back to directive-only context). Staging and production fail startup without keys and a minimum epoch >= 1.

Run the proxy with the same token plus `IBEX_CONTEXT_ENABLED=true` and `IBEX_CONTEXT_GRPC_TARGET=127.0.0.1:9092`; the proxy requires the token when context is enabled. Keep `IBEX_CONTEXT_GRPC_ADDR=127.0.0.1:<port>`: the server itself refuses any bind that is not a loopback IP literal (a hostname such as `localhost` is rejected), and the token is plaintext, so a networked deployment needs TLS before it can be considered.

## Catalog freshness and tests

```bash
go run ./packages/provider/scripts/export_capabilities -o services/context/app/data/model_capabilities.v1.json
go run ./packages/provider/scripts/export_capabilities -check services/context/app/data/model_capabilities.v1.json
cd services/context && .venv/bin/pytest -q
```
