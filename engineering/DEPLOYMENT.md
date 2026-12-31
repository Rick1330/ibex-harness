# IBEX Harness — Deployment

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

## 1) Purpose

This document defines **how IBEX Harness is built, released, deployed, and rolled back** safely.

**Current shipped surface:** `proxy` + `auth` (+ shared packages/infra), as verified by the baseline. Later services (`embedder`, `memory`, `context`, `worker`, `api`, `console`, `mcp-memory`, optional `tokenizer-service`) follow the redesigned phase sequence in [`engineering/roadmap-archive/legacy-roadmap/`](roadmap-archive/legacy-roadmap/) and [`services/README.md`](../services/README.md). Do not assume every service listed below is deployed today.

IBEX Harness has (target topology):

- multiple services (Go, Python, TypeScript),
- strict multi-tenancy and security invariants,
- latency-critical paths (proxy + context assembly),
- stateful dependencies (Postgres, Redis, ClickHouse, MinIO),
- and non-trivial migrations (schema + embedding-profile evolution).

A deployment strategy must guarantee:

- **no downtime** for stateless services when possible,
- **safe schema evolution** without breaking older versions,
- **fast rollback** of application code (forward-only DB migrations),
- **observability gates** to detect regressions during rollout,
- **no secret leakage** through CI/CD or Helm values.

---

## 1.1 IBEX Console runtime and evidence boundary

`services/console` is the canonical authenticated operator application. `site/` is the public documentation site. The baseline does not verify an IBEX Console package, workload, ingress, hostname, deployment workflow, or production artifact; those must not be inferred from this target deployment document.

The runtime owner must approve either (a) a versioned console static artifact/workload with an explicitly owned BFF/API/SSE topology, or (b) a time-boxed transition runtime. The owner must also define secure cookies, CSRF, exact credentialed CORS when cross-origin, security headers, authenticated SSE drain, and default `Cache-Control: no-store` for personalized/RSC/API/export responses. The API owns context, overview, platform-health, and events truth; console owns presentation and server-only DAL/BFF composition, not authorization or evidence.

Staging promotion is an authenticated browser promotion gate for the IBEX Console artifact. It must include OpenAPI snapshot/generated-client/runtime validation, four-role/two-tenant contract and browser checks, accessibility, visual, hostile-content, cache, SSE, and performance gates, plus immutable artifact and rollback evidence. No public-docs smoke test is equivalent.

---

## 2) Environments

### 2.1 Environment list

| Environment | Purpose | Data | Stability | Who uses it |
|-------------|---------|------|-----------|-------------|
| `local` | dev on laptop | disposable | low | engineers |
| `dev` | shared dev cluster | disposable | low | engineers |
| `staging` | production-like | seeded anonymized data | medium-high | engineers + QA |
| `prod` | production | real customer data | highest | customers |

### 2.2 Invariants by environment

- **prod/staging**: security invariants must be identical (auth, RLS, rate limiting)
- **dev/local**: may use simplified deployments, but must not bypass security invariants
- **local** can run in “mock LLM mode,” but the proxy’s auth + rate limit code paths must still execute.

---

## 3) Deployment Models

### 3.1 SaaS (primary model)

- Kubernetes-managed services
- managed or self-managed DBs depending on cost/compliance
- ArgoCD GitOps for deployments
- Terraform for cloud infra provisioning

### 3.2 Enterprise Self-Hosted (secondary model)

- Kubernetes + Helm delivered to customer
- S3-compatible storage via MinIO
- Postgres/Redis/ClickHouse either customer-managed or bundled charts (configurable)
- external secret integration required (Vault, ExternalSecrets, etc.)

**Requirement:** Our charts must support both SaaS and self-hosted.

### 3.3 `v1-single-node` supported profile

ADR-0097 selects **one** v1.0 deployment profile: a single-node, self-hosted Docker Compose project. It is the only
profile a 1.0 claim may cite. Kubernetes, Helm and HA are outside the profile (§10 of the ADR).

**One operator entry point.** `make v1-secrets` generates `infra/compose/v1-single-node/.env` (mode `0600`), the
files under `infra/compose/v1-single-node/secrets/` (directory `0700`; the container copies are `0444` so uid 10001 can
read them), and the `bootstrap/` directory (`0700`, or the directory `IBEX_V1_BOOTSTRAP_DIR` names) that receives the
one-time admin PAT. That directory also carries
`secrets/redis.conf`: the Redis server configuration, regenerated on every run from `REDIS_PASSWORD`, mounted
read-only at `/run/secrets/redis.conf`. The password is a `requirepass` directive there rather than a `--requirepass` argument, so it does not appear in the
container's command line: `podman inspect` shows only the mount path, and `/proc/*/cmdline` shows `redis-server
/run/secrets/redis.conf`. The Redis service environment carries no password, and the healthcheck does not use
`REDISCLI_AUTH`: it reads the `requirepass` directive from the mounted file and sends `AUTH` over stdin. The runtime
clients that talk to Redis still carry the password inside `REDIS_URL` (the API also sets it in
`IBEX_API_CELERY_BROKER_URL`); those are the remaining environment surface and a separate profile-wide migration.
`docker compose config` resolves those `${REDIS_PASSWORD}` references, so **its output contains the password in clear
text**: never paste it, in whole or in part, into an issue, a pull request, or a chat, and redact every `REDIS_URL` and
`IBEX_API_CELERY_BROKER_URL` before sharing an excerpt. `secrets/redis.conf` is therefore a required input to
`docker compose up` — an install created before it existed must rerun `make v1-secrets` (or the whole profile, via
`make v1-up`, which runs the generator first). `make v1-up` recreates only `redis` when the active `redis.conf` digest
differs from the digest recorded at the last successful start, so rotating `REDIS_PASSWORD` and running
`make v1-secrets` then `make v1-up` (or `make v1-up` alone) does not leave the healthcheck reading a file the running
server has not loaded. The applied digest lives next to the generated `.env`
(`infra/compose/v1-single-node/.redis-conf-applied`, mode 0600, gitignored); it is a state digest, not a container
secret or a backup input. `make v1-up` captures that digest **after the image build and immediately before the containers
start** (`.redis-conf-applied.pending.<make pid>`, same directory and mode, removed once the marker is written), and
promotes it only when `redis.conf` is byte-identical after startup. A `make v1-secrets` that lands during the build is
therefore the configuration redis loads and is recorded; one that lands while the containers start leaves the loaded
configuration unknown, so the marker is discarded and the next `make v1-up` recreates `redis` instead of trusting a
file the running server may never have read. `make v1-secrets` alone rewrites the file but does not restart a running redis; the running
server keeps the previous password until `make v1-up` applies the digest. If the engine bind-mounts the file secret
(a live view), a rotation before `make v1-up` can mark `redis` unhealthy until the recreate; if it copies the secret at
create time, the container keeps the old copy. The `.env` also carries the
five capability-login passwords `IBEX_RUNTIME_DB_PASSWORD`, `IBEX_AUTH_DB_PASSWORD`, `IBEX_WORKER_DB_PASSWORD`,
`IBEX_BOOTSTRAP_DB_PASSWORD` and `IBEX_CONTEXT_DB_PASSWORD`, plus the dedicated per-agent memory credential sealing
key `IBEX_MEMORY_CREDENTIAL_KEY` (ADR-0108); `migrate provision` is the capability passwords' only writer, and
`bash infra/scripts/gen-v1-secrets.sh --force` preserves the sealing key. `make v1-up` rebuilds the
application images, starts the profile, waits until every required service reports healthy (up to TEI's two-hour
first-start window; override with `IBEX_V1_HEALTH_ATTEMPTS`), and prints the URL plus the PAT hint. `make v1-down` stops it without deleting volumes; `make v1-migrate` re-runs the one-shot migration
service and `make v1-provision` re-runs the one-shot capability-login provisioning service; `make v1-logs` and
`make v1-ps` are the operator inspection commands.

**Worker enqueue claim key.** The proxy→worker enqueue path requires a shared `IBEX_WORKER_ENQUEUE_CLAIM_KEY` distinct
from `IBEX_WORKER_ENQUEUE_API_TOKEN`. `make v1-secrets` generates it in `.env`. The proxy refuses startup when enqueue
is configured (`IBEX_WORKER_ENQUEUE_BASE_URL` and `IBEX_WORKER_ENQUEUE_API_TOKEN` set) and the claim key is missing,
blank, or equal to the bearer; the worker's enqueue server does not start and `GET /ready` returns 503 in those cases.
An install created before this key existed must rerun
`make v1-secrets` before `make v1-up`; the old token is no longer accepted as the claim key. Rotation has no grace
period and only one claim key is active: edit `IBEX_WORKER_ENQUEUE_CLAIM_KEY` in `.env`, then run `make v1-up`, which
recreates both `proxy` and `worker` containers with the updated environment together (plain `docker compose restart`
does not apply env changes). Claims signed with the previous key are rejected with `403 claim_invalid`;
an enqueue rejected during or after the switch fails open at the proxy with the session buffer retained. Never paste
the key value into an issue, a pull request, or a chat.

**Management API rate limiting.** Login is limited per ASGI peer (default
`IBEX_API_RATE_LIMIT_LOGIN_PER_MINUTE=30`) and authenticated management traffic per verified organization (default
`IBEX_API_RATE_LIMIT_MANAGEMENT_PER_MINUTE=600`), both in a fixed 60-second window with a 90-second Redis key TTL.
`IBEX_API_REDIS_URL` is required outside development; without it or when it is unreachable, rate-limited requests
fail closed with 503 `SERVICE_DEGRADED` and `/ready` returns 503 (development falls back to a per-process in-memory
limiter). Forwarding headers and source ports are ignored, so behind the shared edge/BFF loopback transport peer all
browser logins share one bucket rather than per-end-user IPs; tune the login limit for this profile. The Compose
profile passes all three rate-limit variables from `.env` with defaults 30, 600, and 250 ms. The API launch keeps
uvicorn `--no-proxy-headers`; trusted-loopback `X-Forwarded-Proto` is adopted only for URL scheme/slash redirects,
never peer/bucket identity, and `/ready` checks Redis status plus a bounded read/write probe when configured.
Over-limit responses are 429 `RATE_LIMITED` with `Retry-After`.

**Three one-shots, in start order: `migrate`, `provision`, `bootstrap`.** `provision` runs `migrate provision` from the
same `infra/migrations/Dockerfile` and the same owner DSN as `migrate`. In one transaction it writes one SCRAM verifier
per capability login — `ibex_runtime`, `ibex_auth`, `ibex_worker`, `ibex_bootstrap` and `ibex_context`, which the
migrations create inert with no password and `CONNECTION LIMIT 0` — and lifts that connection limit. It reads the five
secrets from the profile `.env` and fails the transaction when one is missing, not printable ASCII without spaces, not
pairwise distinct, or equal to the owner credential, because credential reuse would silently collapse two roles into
one. It then asserts the postcondition before committing: every one of the five is a non-superuser login with
`NOBYPASSRLS`, `NOINHERIT`, `NO CREATEDB`, `NO CREATEROLE`, `CONNECTION LIMIT -1` and no expired validity;
`ibex_runtime` and `ibex_auth` reach `ibex_app`, `ibex_worker` reaches `ibex_app`, `ibex_purge` and the NOLOGIN
`ibex_usage_export` delivery capability, `ibex_bootstrap` reaches nothing, `ibex_context` has no table grant (its only
read path is EXECUTE on `ibex_core.lookup_agent_memory_credential`), and every login is refused any role it does not
require (`ibex_service`, `ibex_purge`, `ibex_bootstrap`, `ibex_auth`, `ibex_usage_export`). A stray `GRANT` fails
provisioning instead of widening a login. `bootstrap` (the identity one-shot) runs last.

**A failed `provision` is a half-up profile, by design.** `bootstrap`, `auth`, `proxy`, `api`, `memory` and `worker`
wait on `provision` completing rather than on `migrate` alone, so a non-zero exit leaves Postgres, Redis, the edge, the
`migrate` one-shot and the console up — the published port is listening and the console has no upstream — while none
of the gated services started and context gates transitively through proxy/memory/bootstrap. That is the safe half:
no request is answered and there is no partial identity. It
is also the confusing half, because the datastores report healthy while the profile does nothing; read `make v1-ps`
for the `provision` exit code before reading any other service's state. `make v1-provision` rebuilds the one-shot's
image and re-runs it, honouring `depends_on`, so the credential write is repaired without a teardown.

**Every application service connects on its capability login.** The profile's seven application DSNs name the login
directly: `bootstrap` uses `ibex_bootstrap` (`POSTGRES_DSN`), `auth` uses `ibex_auth` (`POSTGRES_DSN`), `proxy` uses
`ibex_runtime` (`POSTGRES_DSN`), `api` and `memory` use `ibex_runtime` (`IBEX_API_DATABASE_URL`,
`IBEX_MEMORY_DATABASE_URL`), `worker` uses `ibex_worker` (`POSTGRES_DSN`, also the DB credential lookup login), and
`context` uses `ibex_context` (`IBEX_CONTEXT_DATABASE_URL`, credential lookup only, ADR-0108). Each long-running
service asserts the connection login at startup and refuses to run on the owner or a superuser, so a DSN that
authenticates successfully on the wrong identity fails the start rather than opening an unfiltered read:
`services/proxy/internal/bootstrap/postgres.go`:280-306, `services/auth/cmd/auth/login.go`:57-84,
`services/api/app/db.py`:46-80, `services/memory/app/capability_login.py`:41-72,
`services/worker/app/db.py`:112-148, and the context DB credential store's login assertion at pool start. Only
`migrate` and `provision` (`POSTGRES_MIGRATE_DSN`) keep the owner DSN, because provision writes each capability role's
password and migrations create cluster-global roles. Row-level security therefore applies to every application
statement.

Live-proven on 2026-11-15: all 13 health-checked containers came up healthy, no application connection is `ibex`, an
unpinned cross-tenant read on `ibex_runtime` raises SQLSTATE `42501`, and a route-level cross-tenant request returns
403. That is a live cross-tenant read plus the integration suites — not a full acceptance suite, and not a two-tenant
browser journey (`P0-21`, `P2-07`). `make repo-guards` runs `infra/scripts/check-tenant-pin.py`, which fails a tracked
Go function that reads an `ibex_core` tenant table or writes `app.current_org_id` without also pinning a tenant role
(both `SET LOCAL ROLE ibex_app` and the `set_config('app.current_org_id', ...)` GUC in the same function, or a pin
wrapper: `pgtenant.PinOrg`, `setOrgRLS`, or `setOrgScope`), and a tracked Python file that writes `app.current_org_id`
without a role pin. The check is same-file and syntactic, and it is neither order- nor path-sensitive, so a pass is not
proof of isolation. Two further exemptions are assumptions about the caller, not proof in the callee: an unexported
`*sql.Tx` helper (or a same-file struct method that uses its `*sql.Tx` field) with no caller visible in the same file
can read a tenant table and pass, and the named transaction helpers (`withTenant`, `withOrgReadTx`, `withOrgTx`,
`withClaimTx`, `settle`) are trusted by name. Functions in the hand-written allowlist are trusted too; every other
function in the file is still scanned.

**One published port.** The Compose project publishes only the edge HTTPS port (`${IBEX_EDGE_PORT:-443}:8443`; rootless
runtimes should set `IBEX_EDGE_PORT=8443`). Datastores, AuthService, context, memory, worker and MCP ports stay on the
internal bridge. The edge returns `404` for `/health`, `/ready` and `/metrics`; the service-specific readiness checks
(auth: Postgres+gRPC; proxy: AuthService+Redis; API: AuthService+Postgres; memory; embedder/TEI; worker ledger, broker
and consumer; console API health; context gRPC health) are reachable only inside the project. Context has no HTTP
`/ready` endpoint — its readiness signal is the gRPC health service. The profile's service table in the deployment
guide lists each check.

**Component matrix and pins.** `services/{auth,proxy,api,memory,context,embedder,worker,console}` plus the one-shot
`migrate`, `provision` and `bootstrap` services, `pgvector/pgvector:0.8.6-pg16@sha256:ccc6e83d…`, `redis:7.4.2@sha256:fbdbaea4…`,
TEI `ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4@sha256:2538ea1c…` serving `BAAI/bge-m3` at revision
`5617a9f61b028005a4858fdac845db406aefb181` (1024 dimensions), and the edge terminator
`caddy:2.11.9-alpine@sha256:0bbb055b…`. The first start is gated on TEI: it downloads roughly 2.3 GB into the
`tei-cache` volume and the health window is two hours, because a slow host must not be marked unhealthy mid-download.
That window is also the bound on `docker compose up`: `embedder` carries
`depends_on: tei: condition: service_healthy`, so the profile does not reach its own post-start waiter until TEI is
healthy or the check fails. Both halves are interpolated — `IBEX_V1_TEI_START_PERIOD` (default `7200s`) and
`IBEX_V1_TEI_HEALTH_RETRIES` (default `360`) — so a caller that cannot wait two hours can tighten them without editing
the profile; `ci.yml` sets `600s`/`30` to bound its job at fifteen minutes. The defaults stay the operator posture.
The volume persists a partial fetch, so re-running `make v1-up` resumes it; a warm volume is the recommended pre-seed
for an offline or bandwidth-limited install. The reference sizing is a 16 GB host: TEI uses about 8 GB RSS with the
2048-token batch and the application plane about 3 GB. The edge shares one network namespace with the proxy, API,
console, and context, so the browser-credential hops are loopback plaintext and never cross the Compose bridge;
AuthService gRPC carries TLS 1.2+ with the per-install CA. Context binds `127.0.0.1:9092` in that namespace and the
profile bounds assembly at 2 s on both sides because CPU TEI query embedding cannot fit the 45 ms development default.
The proxy verifies signed policy snapshots with the generated `policy_public_keys.json` (key id `v1`); staging and
production refuse to mount protected routes without a verifier. Protected-profile context assembly verifies the same
generated key set (`IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE` mounted from `policy_public_keys.json`, with
`IBEX_CONTEXT_POLICY_MIN_EPOCH=1`) and binds the signed snapshot fields to the principal; `IBEX_ENV` is explicit for
the context process, and development without keys keeps the legacy unsigned compatibility path (ADR-0102). Internal
shared-token HTTP and the Redis password on the host-local bridge are recorded limitations, not a public interface.

**Identity bootstrap.** The one-shot `bootstrap` service creates the organization, owner user, default agent, allow-all
model policy and the memory service token in one transaction, then writes the admin PAT to the host bind mount
`infra/compose/v1-single-node/bootstrap/` by default, or to `IBEX_V1_BOOTSTRAP_DIR` when it is set (directory `0700`,
file `0600`; inside the container `/run/ibex/bootstrap.pat`).
Retrieve it with `make v1-bootstrap-pat`, store it, then delete the file. It is written once, never to the logs or to
the process output, stored only as an Argon2id hash, and is not recoverable. The bind directory is the profile
`bootstrap/` directory by default; `IBEX_V1_BOOTSTRAP_DIR` selects another canonical directory under the operator's
home, state or runtime directory for an isolated run, and the profile directory is refused as an override so a
separate run cannot write the profile PAT. `IBEX_BOOTSTRAP_PAT_FILE` is required
for a first install, so the command cannot fall back to printing the credential. The memory token is a separate
scoped `service_token` (`MemoryRead|MemoryWrite`) used by context and worker; reconciliation binds it to an active
owner and agent and fails closed when either is missing. The committed `seed_dev.sql` token is **not** used. The
optional `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` list reconciles one additional `service_token` row per `(org, agent)`
named `memory-agent-service` (permissions 3, `user_id` NULL, active-agent-only; a first run with entries is refused
until the organization exists) and seals each token into `ibex_core.agent_memory_credentials` under
`IBEX_MEMORY_CREDENTIAL_KEY` (ADR-0108, migration `000103`). When the key is configured, bootstrap also auto-mints and
seals a token for the default agent if the map has no entry for it, and each run sweeps inactive/deleted agents. Mint
entries with `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID`. In the v1 profile context and worker use
`IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db` / `IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE=db` and resolve the exact
`(org, agent)` sealed row from the database, so no token values are placed in context/worker env maps; those maps
(`IBEX_CONTEXT_MEMORY_CREDENTIALS`, `IBEX_WORKER_MEMORY_CREDENTIALS`) are legacy `env`-mode only and are refused in
`db` mode. Removing an entry for an active agent from the bootstrap map does not revoke its row; archive/delete
revokes immediately and the next bootstrap reconcile sweeps inactive agents, and a revoked row is refused until
explicitly deleted.

**A second consumer sets its own bootstrap directory.** The mount above is `${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}`. The
one-shot writes the installation's only admin PAT there, so a second consumer of the same profile in the same checkout —
a second Compose project, a test harness, a dependency-triggered start — must point `IBEX_V1_BOOTSTRAP_DIR` at its own
private directory instead of writing into, and potentially replacing, the credential of the installation already there.
`infra/scripts/lib/v1-bootstrap-dir.sh` is the only resolver: it applies Compose's precedence (process environment, then
the selected profile env file, then `./bootstrap`). An explicit override is strictly validated: a non-canonical,
symlinked, foreign-owned or wrongly permissioned directory is refused without being touched, and a new one is created
`0700` only after the parent that already exists is confirmed present; the resolver does not inspect that parent's mode,
and it never creates or chmods an ancestor. The profile default keeps the previous behaviour — it is
created when absent and tightened to `0700` — so a checkout reached through a symlinked ancestor is not refused; its
own leaf may not be a symlink, because `chmod` would follow it, so a link there is refused before anything is created
or tightened.
`dev-tool.sh` plans the directory without creating it for every command, renders the bind source, and
blocks `up`/`run` unless the provider agrees with the resolved value; the directory is created only after the render
agrees, so the `build` a start runs first cannot create or tighten it ahead of that check. A PAT read is plan-only:
`make v1-bootstrap-pat` and the smoke's internal read resolve the same directory but create and chmod nothing, so an
absent credential returns the existing missing-PAT result instead of manufacturing a directory. Only `up`/`run` after
their render proof, `gen-v1-secrets.sh`, and the explicit `v1 bootstrap-dir-create` command create the directory; the
journey calls that command after its own rendered-bind proof and creates its private state-root parent first. The render is always
performed with the resolved value passed explicitly, including the profile default, so a start and the PAT read agree
for any combination.

The two inspection commands are not the same check. `v1 bootstrap-dir` plans **and validates**: it applies the
precedence, every override rule and the default leaf's refusals, so it applies every refusal a start applies before it
creates anything; a start can still fail later, at creation or at its render proof. `v1 bootstrap-dir-create` is the
deliberate materialiser: it plans, then creates or tightens the leaf at `0700` (an operator override still refuses a
missing parent; the journey creates its own state-root parent first). `v1 pg-env` prints the running postgres
container's effective `POSTGRES_USER`/`POSTGRES_DB`, and `v1 pg-exec`/`v1 pg-exec-rows` run queries with those settings
instead of trusting `.env`.
`v1 bootstrap-bind-source` **only renders**: it prints the bind source the provider produces for the effective value
without validating it, so an absolute override that exists with a foreign owner or a mode other than `0700` is printed
there and refused by a start. It answers "what would be mounted", not "is this usable".

`make v1-up` orders these differently, by design: it runs `gen-v1-secrets.sh` before `v1 up`, and the generator creates
the bootstrap directory itself, after the same resolver validation and before it writes `.env` and the file secrets. The
directory can therefore exist before the start's render proof runs; that proof guards the start, not the generator's
creation, and a provider that would render another source still blocks `v1 up` with nothing further created.
`gen-v1-secrets.sh` refuses a bootstrap override that is, or lies inside, the secrets or
certs directory it writes and tightens. `down` and `stop` select a relaxed teardown path in code, and when the
effective value would not parse as a mount source they omit it (supplying an empty interpolation value after the profile
env file when that file carries the unusable value) so Compose uses the profile default mount spec; the project is still
stopped by its fixed name `ibex-v1-single-node`, and the omission, reason and value used are logged. No environment
variable can enable that relaxed path for `up`/`run`. The rootful `sudo -n podman` basis is simulated in the tests with a
fake sudo that drops the environment; no test invokes real sudo. `gen-v1-secrets.sh --force` carries an env-file-only
`IBEX_V1_BOOTSTRAP_DIR` across the rewrite and says so. `bash infra/scripts/dev-tool.sh v1 bootstrap-bind-source` prints
what the profile actually mounts. The variable is documented in
[`ENVIRONMENT_VARIABLES.md`](ENVIRONMENT_VARIABLES.md) §15.2.

**Posture.** The tracked `infra/compose/v1-single-node/.env.example` defaults to `IBEX_ENV=staging` + `IBEX_LLM_MODE=mock` so the
profile starts on a clean host without an external LLM. The supported deployment posture is `IBEX_ENV=production` +
`IBEX_LLM_MODE=live` with an operator-supplied provider key or self-hosted LLM; the example carries the commented
production block. The mock LLM is a deterministic fixture, not a production provider.

**Exclusions (verbatim from ADR-0097 §10).**

- Kubernetes, Helm and any HA topology; no rolling upgrade; a restart is an outage.
- Hosted or measured SLOs; no p99 claim, and no benchmark result is an SLO.
- Response-bound evidence acknowledgement. Evidence is acknowledged post-response, on the durable outbox commit.
- The run envelope as a runtime artifact: no persistence, replay, or approval consumption exists in the repository today, so 1.0 cannot claim it.
- `DecisionService`, MCP writes (MCP memory is read-only and default-off; MCP operator is not published).
- The platform-tier Console surfaces (ADR-0089). Only the `core` surfaces are in scope.
- ClickHouse and MinIO/S3 projections, the reranker, and the observability stack: optional, default off.
- Multi-user authentication. `PrincipalContext` is unsigned and confined to a loopback namespace, so per-user
  authentication and any non-loopback deployment are unsupported.

**Upgrade and rollback.** Upgrade is a stop-the-stack operation: stop the stack, take a database snapshot, run the
one-shot migration and provisioning services, then start the new images by digest. Rollback restores the snapshot and
starts the previous digests. Migrations are forward-only: starting an older image against the migrated schema is not a
supported rollback. The capability verifiers live in the database (`pg_authid`), so a restore reverts them to their
snapshot state: a start after a restore must let `provision` run again — `make v1-up` does — before a service
authenticates with a credential rotated after that snapshot. The recorded rehearsal and its limits are in
[`evidence/upgrade-rollback/README.md`](evidence/upgrade-rollback/README.md): it covers an isolated `v0.1.10`→head
core slice (schema 76→80, pgBackRest snapshot, restore rollback with tombstone/outbox preservation), not a full
profile or `v0.1.9`→1.0 closure — `v0.1.9` predates the profile and lifecycle columns, `TEI`, `embedder`,
`memory`, `worker`, and `context` were not started on the 14 GB host and the chat/search paths were not exercised,
the snapshot is an online full backup with application services stopped, no post-snapshot external ledger replay
was modelled, and no RPO/RTO is claimed.

#### Backup and point-in-time recovery (pgBackRest)

The profile's Postgres image is built from `infra/compose/v1-single-node/postgres/Dockerfile` (base
`pgvector/pgvector:0.8.6-pg16` pinned by digest) and adds `pgbackrest` 2.60.0, so the archive command and every base
backup run inside the cluster container where the data directory is. The Compose service is
`image: ibex-v1-postgres:local`; the upstream digest is repeated in a comment above the service so the pin stays visible
from the Compose file.

**Continuous WAL archiving.** Postgres starts with `wal_level=replica`, `archive_mode=on`, `archive_timeout=60` and
`archive_command=pgbackrest --config=/etc/pgbackrest/pgbackrest.conf --stanza=ibex-main archive-push %p`.
`restore_command` is deliberately not set on the running server: recovery parameters exist only for the duration of a
restore, where pgBackRest writes them into `postgresql.auto.conf`. The stanza sets `archive-async=n`: a failed push must
block WAL recycling so the failure is visible in `pg_stat_archiver` instead of being retried behind the server's back.
The cost is that a repository outage retains WAL in `pg_wal` (see the risk note below).

**Repository.** `repo1` is an S3-compatible store at `http://objectstore:9000`, bucket `ibex-pgbackrest`, path-style
addressing, AES-256-CBC repository cipher, `repo1-retention-full=2`. The `objectstore` service is MinIO — Chainguard's
build, pinned by digest (`cgr.dev/chainguard/minio:latest@sha256:bd014394a80898e68c149f2311fdf8d5a2c2f3bb2c33b9327ae6d02b4b065ae1`),
the same pin the dev stack uses. It is not the upstream image because MinIO stopped publishing community images to Docker
Hub and Quay, so no upstream image can be pulled, let alone pinned. Two one-shots gate it: `objectstore-volume-init`
chowns the data volume to the image's uid 65532 before the server starts, and `objectstore-init` creates the bucket with
`mc mb --ignore-existing` and verifies it. MinIO allocates object storage on write and does not preallocate a repository
file per volume, so the data volume holds only what the backups contain. The stanza config is vendor-neutral: pointing
`repo1-s3-endpoint` at any other S3-compatible deployment changes nothing else in the profile. This store is the
pgBackRest backup repository, distinct from the optional MinIO/S3 projection ADR-0097 §10 leaves optional/default off
(`engineering/adr/0097-v1-supported-profile.md`:215). `ibex-pgbackrest` is the only created bucket
(`infra/compose/v1-single-node/compose.yml`:209-225). `ibex-sessions` is not created because no service in this profile
sets worker `S3_*` variables, so the worker never writes to object storage (`compose.yml`:206-208).

**Config and credentials are separate.** `make v1-secrets` writes `infra/backup/pgbackrest/pgbackrest.conf` (mode `0644`,
no secrets) and adds `IBEX_OBJECTSTORE_ACCESS_KEY`, `IBEX_OBJECTSTORE_SECRET_KEY` and `PGBACKREST_REPO1_CIPHER_PASS` to
the `0600` `.env`. The directory containing the config is bind-mounted read-only at `/etc/pgbackrest` in the postgres
container, which runs as uid 999: mounting the directory rather than the single file means a regenerated config (the
generator replaces the file with `mv -f`) is visible to a running container instead of leaving it pinned to the old inode.
The config must be world-readable and must therefore carry no secret; Compose passes the three credentials as
`PGBACKREST_REPO1_S3_KEY`, `PGBACKREST_REPO1_S3_KEY_SECRET` and `PGBACKREST_REPO1_CIPHER_PASS` in the container
environment. The generated config is a build artifact, not source: regenerate it with `make v1-secrets` and keep it out of
version control. A custom `PGBACKREST_CONF` is mounted by the restore at the in-container path; the backup path execs into
the running container, so it refuses a config that does not match the container's copy rather than reporting a backup
against a repository the restore will not read. `--force` preserves `PGBACKREST_REPO1_CIPHER_PASS`; rotating it is the
explicit `--rotate-pgbackrest-cipher` operation, and it is refused while a value exists because the old passphrase is the
only key to the existing backups.

**Stanza initialisation.** `stanza-create` is idempotent. `make v1-up` runs it soft after the health wait, so a repository
outage prints a loud warning and leaves the profile serving instead of blocking startup; `make v1-backup-init` is the
strict form that fails instead.

| Command | What it does |
|---|---|
| `make v1-backup` (`TYPE=full` default) | Full backup; `TYPE=diff`, `TYPE=incr`, `TYPE=check` for the others |
| `make v1-backup-init` | Create/verify the stanza and repository; fails loudly if archiving cannot be armed |
| `make v1-restore` | Restore the newest backup over the live volume; stops Postgres, restores with `--delta`, then starts and verifies the cluster |
| `make v1-pitr TARGET=<ISO8601>` | Restore to a timestamp (`--type=time --target-action=promote`); same stop/verify sequence as `v1-restore` |
| `make v1-pitr TARGET=… SCRATCH_VOLUME=<name>` | Same target, into a separate volume, leaving the live cluster running and untouched; verifies the recovery point and measures post-restore tenant isolation read-only |

**What a destructive restore does, in order.** `infra/scripts/platform/pgbackrest-restore.sh` stops the `postgres`
service through the profile's Compose file (the `stopping Postgres before restore` block), resolves the live volume from
Compose metadata (`resolve_compose_volume`), and runs `pgbackrest restore` inside the Compose network. The restore
carries `--delta` (`destructive_restore_args`): pgBackRest refuses a non-empty `pg1-path`, and the live data directory
is non-empty by definition, so without `--delta` the command would abort after Postgres is already stopped. A
point-in-time run adds `--type=time --target=<normalised> --target-action=promote` (`restore_args`); the target is
validated as ISO-8601 and its `T` separator and `Z` suffix are rewritten to the `+00` offset pgBackRest's parser accepts
(the `PGBACKREST_RESTORE_TARGET` validation block). The script then proves the result before reporting it: `PG_VERSION`
must exist on the volume *before* the server is started (`verify_destructive_restore_compose`), because the image's
entrypoint runs `initdb` on an empty `PGDATA` and a liveness check alone would report a fresh cluster as a successful
restore; only then does it start Postgres and require `pg_is_in_recovery()=false`. `[restore] ok` is printed after that
proof, and **both destructive paths leave the cluster running and verified**. They do not stop the application services
— an operator drains those before a restore, and the restore runbook states that sequence.

**Credentials.** `make v1-restore` and `make v1-pitr` export `PGBACKREST_REPO1_CIPHER_PASS`,
`PGBACKREST_REPO1_S3_KEY` and `PGBACKREST_REPO1_S3_KEY_SECRET` from the profile's `0600` `.env`
(`v1_backup_env` in `infra/scripts/dev-tool.sh`). The script writes them to a `0600` file created with `mktemp`, passes it to the
engine with `--env-file`, and removes it on exit (`write_credential_env_file`). It does not use `-e VAR`: with a
rootful engine (`IBEX_PODMAN_SUDO=1` makes the engine `sudo -n podman`) sudo's `env_reset` drops the exported values, so
a name-only `-e` arrives empty and the restore fails after Postgres is already stopped. Before that destructive step the
script starts a probe container the same way and requires every value to arrive intact (`probe_credential_delivery` and
`compose_restore_available`); a direct invocation with `COMPOSE_FILE` pointing at the v1 profile loads the same three
values from the profile `.env` itself (`load_v1_repository_credentials`). No credential belongs on a command line; a
process listing would expose it.

**Scheduling.** There is no looping backup service in the profile: a restart-looping scheduler inside Compose is a second
scheduler with its own failure mode and no host-level visibility. Schedule `make v1-backup` from the host instead — a
systemd timer or a cron entry — and monitor `pg_stat_archiver.failed_count` plus the freshness file the script writes
(`ibex-last-backup.txt` and `ibex_backup_metrics.prom`). The textfile collector reads `/var/lib/ibex/backup`; a non-root
operator whose profile has not created that directory gets a loud warning naming the fallback path
(`${XDG_STATE_HOME:-$HOME/.local/state}/ibex/backup`) and must either point the collector there or set
`IBEX_BACKUP_STATE_DIR=/var/lib/ibex/backup` and make it writable. A metric written where the collector does not read is
invisible, so the warning is part of the contract rather than advice.

**Proving PITR without touching live data.** `SCRATCH_VOLUME` restores beside the running cluster and is the recommended
first rehearsal for any target an operator intends to use in an incident: create the volume first
(`podman volume create <name>` or `docker volume create <name>`), then
`make v1-pitr TARGET=… SCRATCH_VOLUME=<name>`. The scratch branch stops nothing and never mounts the live data
directory (`infra/scripts/platform/pgbackrest-restore.sh`, the `SCRATCH_VOLUME` branch), and it restores without
`--delta` because the volume is empty. The restore runs the profile image as uid 999 so the restored files are readable
by the server, and the printed next step starts the scratch cluster with `-c archive_mode=off` so the restored timeline
cannot write into the live repository (the `archive_mode=off` in that printed `run` command); the scratch copy is left
stopped until that command is run. The script itself starts that verification container with `archive_mode=off`, reads
`pg_is_in_recovery()` and `pg_last_xact_replay_timestamp()`, records the size and row counts, and — on the scratch branch
only — measures post-restore tenant isolation read-only as `ibex_app` in one transaction (two active organizations, each
visible under its own `app.current_org_id` and hidden under the other's), then removes the container. The destructive
host/Compose branch does not measure isolation. Verify with
`pg_is_in_recovery()`, `pg_last_xact_replay_timestamp()` and a row-level check around the target. A restore into the live
volume must run as uid 999 as well; a root-owned restore leaves a data directory the server cannot read.

**Every PITR run leaves a report.** `make v1-pitr` does not only perform the restore: it writes `pitr-report.json`
through the same writer the restore drill uses (`infra/scripts/platform/pitr_report.sh` →
`restore_drill_report.py`), so the artefact an operator reads at 03:00 and the artefact a pull request commits cannot
drift apart. The path is `IBEX_PITR_REPORT`, else `PITR_REPORT=` on the `make` line, else
`${RESTORE_DRILL_REPORT_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}}/ibex/restore-drill/pitr-report.json`; the default is
the per-user state directory because a non-root operator cannot write `/var/lib/ibex`. A run that never reached the
restore — a missing repository config, an unresolvable runtime, a missing scratch volume — still writes a report, with
`mechanism: "unavailable"` and a non-empty `blocked_by`. A run that fails *after* the restore started writes the same
reason under `blocked_by` with the mechanism it actually used. The writer refuses an `unavailable` report without that
reason, and refuses `rpo_pass` for any mechanism other than `pgbackrest_wal`, for a targeted restore, when the restore
did not complete, when either frontier instant is missing or unreadable, when the number is not an integer or does not
match the difference the two instants produce, or when it is above the 300 s target. A number carried without a pass is
held to the same consistency rules. A measured tenant-isolation failure is refused unconditionally; the scratch PITR
branch passes its measured isolation result, while an unmeasured run records null with the residual. The report is
written atomically, and a run whose report cannot be written exits
non-zero: a run that cannot produce evidence must not look like one that did. A PITR report does not advance
`ibex_restore_drill_last_success_unixtime`: that gauge means the scheduled drill ran, and a rehearsal must not mask a
drill that stopped.

**How to describe the number.** The report supports "upper bound demonstrated at `<instant>`" and "RPO ≤ X,
demonstrated `<instant>`". It does not support "measured RPO", "exposure", "steady-state RPO", "guaranteed" or "the RPO
is X": one run demonstrates one frontier, not a distribution, and the number is a bound rather than an observation. The
number is wall-clock: it includes any idle time between the last write and the stop, so an operator reading a 300 s
target must know that a quiet cluster can miss it with no archive fault at all.

**What a committed report contains.** `restore-drill-report.json` and `pitr-report.json` share one schema:

| Field | Meaning |
|---|---|
| `drill_kind` | `restore-drill` (dump/restore drill) or `pitr` (point-in-time rehearsal) |
| `drill_started_at`, `environment_class` | When and where the run happened, e.g. `local-podman-scratch`; a local result is not a hosted one |
| `blocked_by` | Names what stopped the run. Always set when `mechanism` is `unavailable`; also set when a restore that had started failed, with the mechanism it actually used |
| `postgres.mechanism` | `pgbackrest_wal`, `pg_dump_fallback`, `unavailable`, or `unmeasured` |
| `postgres.restore_target` | Which restore target the producer actually used, recorded from the branch it took: `scratch` for a volume restored beside the live cluster, `host` for the real data directory. A fact about the run, not an exemption key. Null when no restore was attempted |
| `postgres.wal_archive_ok` | `pg_stat_archiver` showed at least one archived segment with a `last_archived_time`; read at the start of the run — before the drill's backup, and before the restore for a PITR rehearsal. A **diagnostic** that does not gate `rpo_pass`: on a freshly initialised stanza it reads `false` for a run that demonstrably worked |
| `postgres.wal_archive_upload_age_sec` | Age of the newest archive **upload** when it was sampled. A diagnostic, not a claim: upload completion is not the transaction time the segment carried, and a push slower than `archive_timeout` leaves the counters looking drained over an older frontier |
| `postgres.wal_archive_timeout_sec` | The live cluster's `archive_timeout`, read with the archive facts. A **diagnostic**: it is not part of the bound, because the bound is the frontier the restore demonstrated |
| `postgres.wal_archive_wal_segment_size` | The cluster's `wal_segment_size` in bytes, which sets how many segment files one WAL log id holds (`2^32 / size`: 4096 at 1 MiB, 256 at 16 MiB, 64 at 64 MiB). Null when it was not measured |
| `postgres.wal_archive_backlog` | Whether the archive queue looked drained (`false`), did not (`true`), or could not be told (`null`). Neither shipped producer measures the continuity input, so the reports they write record `null`: PostgreSQL retains already-archived segments in `pg_wal` until recycling, so a count of segments older than `last_archived_wal` does not mean they are pending archival — a healthy PITR run reported a backlog until those files were recycled. The writer still computes the field from the environment, so an exported `WAL_ARCHIVE_OLDER_SEGMENTS` (with the other archive inputs) puts a non-`null` value in a report; nothing gates on it, so no verdict changes. The key is kept as a diagnostic: what a restore shows is narrower — that the WAL needed to reach its recovered frontier was present and replayable, not that the queue is drained or the archive continuous beyond it |
| `postgres.wal_archive_quiesced_at` | The instant archiving stopped, recorded after the stop returned and only when a stop happened. Nothing new is archived after it, so the recoverable frontier is frozen there. Null on a run that stopped nothing (the scratch path) or whose stop failed under `PGBACKREST_ALLOW_UNSAFE_RESTORE=1` |
| `postgres.rpo_upper_bound_sec` | The RPO **upper bound**: `ceil(wal_archive_quiesced_at − recovery_replay_timestamp)`, rounded up, carried only for an untargeted `pgbackrest_wal` restore. It is the wall-clock distance to the newest commit the restore could recover, so it includes any idle time between the last write and the stop; a quiet cluster can miss a short target with no archive fault. Null when either instant is missing or unreadable, or when the difference is negative; a zero difference is `0` (the restore proved the frontier at the quiesce instant). Also null on every targeted restore — a targeted run proves the target, not an RPO |
| `postgres.target_timestamp` | The recovery target the run asked for, or null |
| `postgres.recovery_target_reached` | Whether the restored cluster's last replayed transaction was at or before that target; null when no target was requested |
| `postgres.recovery_replay_timestamp` | That last replayed transaction, read from the restored cluster for **every** successful restore, not only a targeted one |
| `postgres.cluster_data_bytes` | `pg_database_size` of the restored database; a target reached over an empty cluster is not a recovery |
| `postgres.restored_row_counts` | `organizations` and `memories` read back from the restored cluster |
| `postgres.rpo_pass` | True only for an **untargeted** `pgbackrest_wal` restore that completed, with an integer upper bound inside the target that the validator re-derives from the two instants. A targeted restore never carries it |
| `postgres_rpo_residual` | Why no RPO claim is present: `pitr_unavailable`, `not_pitr_pg_dump_fallback_#869`, or `targeted_restore_proves_target_not_rpo` |
| `tenant_isolation_post_restore` | Tri-state: `true` (measured, passed), `false` (the cross-tenant check ran and did not pass — a measured failure, refused first and unconditionally and never evidence-eligible), or `null` (not measured in this run). The scratch PITR branch measures post-restore isolation read-only and passes a measured `true` or `false`; a `false` exits non-zero. A `null` is accepted in three cases only: an unmeasured PITR run (the destructive host/Compose branch, or a scratch run with fewer than two active organizations or unreadable ids), which records `residual: "tenant_isolation_not_measured_pitr"`; a run whose `postgres.mechanism` is `unavailable`, which restored nothing and so has nothing to isolate, and which carries no tenant-isolation residual because its `blocked_by` already names the gap; and an `ALLOW_NO_DB` smoke, which prints `WARNING: tenant isolation not proven` and records `residual: "tenant_isolation_unproven_no_postgres"`. A `null` that is none of those three is refused with `tenant isolation was not measured` — a scheduled drill included, because the drill is where isolation is proven. This measurement does not change RPO claims or close P0-10 |

**The drill's `--mechanism=pgbackrest` removes the fallback.** `infra/scripts/platform/restore-drill.sh` accepts
`--mechanism=auto|pgbackrest|pg_dump` (or `IBEX_DRILL_MECHANISM`), and `--target=<ISO8601>` (or `IBEX_DRILL_TARGET`).
`auto` is the historical behaviour: pgBackRest when the host runtime and repository are present, `pg_dump` otherwise.
`pgbackrest` makes the pgBackRest branch mandatory: if the binary, the repository config, or the compose-volume binding
is missing, the drill fails before it seeds a fixture or starts a stack, writes an `unavailable` report naming the
blocker, and exits non-zero. It never degrades into `pg_dump`, because a silent switch to `pg_dump` is how a dump run
became a committed report that could never show a PITR mechanism. A pgBackRest backup that fails after the readiness
check (a repository outage, an unarmed stanza) is treated the same way: the drill stops instead of inducing data loss
with no recoverable backup. `pg_dump` forces the fallback for environments that only want the RTO and isolation halves.

**Risk: WAL retention during a repository outage.** With `archive-async=n`, a failed `archive-push` blocks WAL recycling,
so `pg_wal` grows until the repository returns or the disk fills. That is the intended trade — a silent data-loss risk is
worse than a visible disk alarm — but it must be monitored: alert when `pg_stat_archiver.failed_count` increases and on
`pg_wal` size, and treat an object-store outage as a P1 with a bounded time-to-disk-full. Retention is
`repo1-retention-full=2`, so two full backups are kept; a longer window is an operator decision, not a default. On a
fresh install the first archive attempts can fail before `objectstore-init` creates the bucket; those segments stay in
`pg_wal` and are retried, so `archived_count` advances once the stanza is armed. Expect a non-zero `failed_count` at
first start, and alert on it increasing *after* the profile reports up.

**What this does not claim.** This section documents the single-node profile's backup and PITR mechanics. It does not
claim a measured RPO/RTO SLO, an off-site replica, or that the drill has run in a hosted environment; the drill evidence
is local and must be repeated per install.

#### Two-tenant C2B observation on a disposable install

`infra/scripts/probes/b2_probe.py` is a standard-library observer for a prepared `v1-single-node` profile. It has no
lifecycle capability: it does not build, start, stop, restart, tear down, back up, reconcile credentials, infer
ownership, recover a service, or arbitrate a launcher, and there is no code path for one. Preparation and teardown are
the operator's. The probe also **mutates** the install (it writes memories and chat runs for both tenants), so it must
run only against a disposable install with disposable volumes: never a shared, developer, staging, or production
profile, and never an install whose volumes will be reused. One run per install.

**Run against a separate checkout, never the canonical checkout.** Create a dedicated clone or Git worktree and run
every command below from it. The profile resolves its `.env`, its file secrets, its `bootstrap/` directory and its
compose file relative to the checkout, so the checkout is what keeps the run away from the canonical install. Give the
run a unique fixed `COMPOSE_PROJECT_NAME`; the profile's volume names are project-relative, so a unique project name
keeps the volumes disjoint. The same exported `COMPOSE_PROJECT_NAME` is the one explicit project input the probe's
memory adapter reads: it resolves the memory container by that project and the `memory` service through native
`podman`, refuses when `podman ps` fails or when it does not find exactly one container, and never falls back to Docker,
another project or the default project. The internal network is **not** project-relative — it is pinned to
`ibex-v1-single-node-internal` — so a run inside a dedicated checkout still must refuse to start if that network already
exists, and the adapter reads that network's membership immediately before every exec: it lists every container attached
to it and refuses when any of them carries another project's `com.docker.compose.project` label, and it refuses when the
network, the membership or a label cannot be read, because an unreadable membership is not proof of isolation. The
membership read and the exec are two separate store operations and Podman holds no lock across them, so that check
narrows the window rather than closing it: a container that joins the network, or changes its label, after the last read
and before the exec is not seen. No command here can close that window, and none claims to. The operator provides the
guarantee by holding **exclusive access to the install for the whole run**: no other project is created on, or attached
to, that network while the probe runs. The procedure below repeats the membership check immediately before the start,
which narrows the earlier window the same way. Everything the run writes is recorded and removed with the checkout.

The probe takes one JSON file on argv:

- `edge_origin` — the profile edge origin, e.g. `https://localhost:443` (printed by `make v1-up`)
- `ca_file` — `<checkout>/infra/compose/v1-single-node/secrets/ca.crt`
- `orgs.a`, `orgs.b` — each `{ "pat_file", "org_id", "agent_id" }`; the PAT is read only from the file
- `inventory_file` — optional declared image inventory; only its file digest and item count are recorded (`declared`,
  not observed), never a value from its contents
- `timeout_seconds`, `poll_seconds` — optional request timeout and trace-poll deadline

Credentials are read only from the PAT files. They are never taken from argv, the environment, or a log, and the
evidence is scrubbed of tokens, cookies, keys, DSNs, and memory content. Before observing any leg the probe verifies
each credential's organization and agent identity through authenticated reads.

The whole procedure, from the designated checkout. It refuses to proceed if the project, its volumes, the shared
network, or any credential path already exists, rather than assuming ownership of an existing install. Every store read
in the preflight goes through the engine `dev-tool` resolves (`v1 engine`), never through plain `podman`, so the
preflight inspects the same store the profile runs in: under a rootful install a plain `podman` would read the rootless
store and clear an installation it never looked at. `v1 engine` resolves that store through the same path Compose and
the memory adapter use, and it ignores `IBEX_CONTAINER_CLI`: that variable is a test-only override the platform scripts
read when invoked directly, so an export cannot make the preflight inspect a store the profile never runs in.

The block between the `c2b-preflight:start` and `c2b-preflight:end` comments below is not documentation prose: a test
extracts exactly those lines and executes them with a stub engine, so a change that makes the preflight fail open turns
`infra/scripts/test-c2b-preflight.sh` red. Keep the markers where they are.

```bash
# c2b-preflight:start (extracted verbatim by infra/scripts/test-c2b-preflight.sh)
set -euo pipefail

# 1. Designate the separate checkout and the run's identities. Both must be set
#    explicitly; nothing below falls back to the canonical checkout or the
#    default project name. The checkout must live under $HOME (or under
#    $XDG_STATE_HOME / $TMPDIR with that variable exported) because the supported
#    bootstrap-directory override is validated to lie inside one of those roots.
CHECKOUT="${CHECKOUT:?set CHECKOUT to a dedicated clone or worktree under \$HOME}"
PROJECT="${PROJECT:?set PROJECT to a unique fixed project name, e.g. c2b-$(date -u +%Y%m%dT%H%M%SZ)}"
BOOTSTRAP="$CHECKOUT/.c2b-bootstrap"
STATE="$CHECKOUT/.c2b-state"
COMPOSE_FILE="$CHECKOUT/infra/compose/v1-single-node/compose.yml"
ENV_FILE="$CHECKOUT/infra/compose/v1-single-node/.env"
CA="$CHECKOUT/infra/compose/v1-single-node/secrets/ca.crt"
SHARED_NETWORK="ibex-v1-single-node-internal"
[[ "$PWD" == "$CHECKOUT" ]] || { echo "run this from the designated checkout: $CHECKOUT" >&2; exit 1; }

# Resolve the engine that owns the containers once, through the same path Compose
# and the memory adapter use: dev-tool selects the runtime (IBEX_RUNTIME) and the
# podman store (IBEX_PODMAN_SUDO and a rootful install). It deliberately ignores
# IBEX_CONTAINER_CLI, a test-only override the platform scripts read, so that
# export cannot point this preflight at a store the profile never runs in.
# Every store read in the preflight below must use this value — plainly
# invoking `podman` would inspect the rootless store while a rootful profile runs
# in the rootful one, so the preflight would clear an install it never looked at.
# The value is one word (`podman`, `docker`) or several (`sudo -n podman`), so use
# it unquoted (the shell splits it) or as an array, and never quote it.
# IBEX_RUNTIME=podman pins this run to the same runtime dev-tool resolved, so
# preparation and every later Compose command stay on Podman and never switch to
# Docker.
export IBEX_RUNTIME=podman
# For a rootful store, export IBEX_PODMAN_SUDO=1 before this line, and for every
# later command in the procedure: it is the store choice the memory adapter reads,
# and this resolution then answers `sudo -n podman`. The preflight and the
# re-check below read the store through it; the `podman compose` invocations in
# the later steps must be run in that same store too.
ENGINE="$(bash infra/scripts/dev-tool.sh v1 engine)"

# Record the inputs before any mutation. STATE is a private directory inside the
# checkout; creating it does not touch the install.
install -d -m 700 "$STATE"
umask 077
cat > "$STATE/inputs.json" <<JSON
{
  "checkout": "$CHECKOUT",
  "project": "$PROJECT",
  "bootstrap_dir": "$BOOTSTRAP",
  "compose_file": "$COMPOSE_FILE",
  "env_file": "$ENV_FILE",
  "source_commit": "$(git -C "$CHECKOUT" rev-parse HEAD)",
  "recorded_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
JSON

# Refuse to infer ownership of anything that already exists. This covers the
# project's containers, its project-relative volumes, the pinned shared network,
# the private bootstrap directory, and this checkout's own credentials.
# Capture each listing, check the command's status, then check emptiness. A
# failing listing has empty stdout, and `set -e` does not stop a `[[ -n ... ]]`
# condition, so an unchecked failure would read as "nothing exists".
project_containers=""
if ! project_containers="$($ENGINE ps -aq --filter "label=com.docker.compose.project=$PROJECT")"; then
  echo "cannot list project $PROJECT containers; refusing to start without proving none exist" >&2; exit 1
fi
if [[ -n "$project_containers" ]]; then
  echo "project $PROJECT already has containers; refusing" >&2; exit 1
fi
project_volumes=""
if ! project_volumes="$($ENGINE volume ls -q --filter "label=com.docker.compose.project=$PROJECT")"; then
  echo "cannot list project $PROJECT volumes; refusing to start without proving none exist" >&2; exit 1
fi
if [[ -n "$project_volumes" ]]; then
  echo "project $PROJECT already has volumes; refusing" >&2; exit 1
fi
# Capture the exit status and the diagnostic, so a permission, daemon or
# transport error is not mistaken for an absent network: only the store's own
# not-found answer proves absence. Any other failure stops here, before the
# start.
net_state_rc=0 net_detail=""
net_detail="$($ENGINE network inspect "$SHARED_NETWORK" 2>&1 >/dev/null)" || net_state_rc=$?
if (( net_state_rc == 0 )); then
  echo "the shared network $SHARED_NETWORK already exists; refusing (it is not project-scoped)" >&2; exit 1
fi
if ! grep -qiE '(no such network|network .* not found|network .* does not exist)' <<<"$net_detail"; then
  detail="$(head -c 512 <<<"$net_detail" | tr '\n' ' ' | tr -s ' ')"
  echo "cannot inspect the shared network $SHARED_NETWORK: the inspect failed (exit $net_state_rc)${detail:+: $detail}; refusing to start" >&2; exit 1
fi
for path in "$BOOTSTRAP" "$ENV_FILE"; do
  [[ -e "$path" ]] && { echo "$path already exists; refusing" >&2; exit 1; }
done
for dir in "$CHECKOUT/infra/compose/v1-single-node/secrets" "$CHECKOUT/infra/compose/v1-single-node/certs"; do
  if [[ -d "$dir" && -n "$(ls -A "$dir" 2>/dev/null)" ]]; then
    echo "$dir already holds credentials; refusing to reuse or delete them" >&2; exit 1
  fi
done

# Every command — Compose, the probe's native memory exec and the inventory —
# names this one explicit project and this checkout through these exports. The
# preflight above and the re-check below read the store through the engine
# resolved in step 1, so both inspect the same store as the profile.
export COMPOSE_PROJECT_NAME="$PROJECT"
export IBEX_V1_BOOTSTRAP_DIR="$BOOTSTRAP"

# 2. Generate the checkout's own secrets and start the disposable profile with
#    its private bootstrap directory. `v1-up` builds, starts, and waits for
#    health, then prints the edge URL.
make v1-secrets

#    Re-check network ownership immediately before the start, in the same store
#    ($ENGINE) as the profile. The preflight above ran once, and the pinned
#    network is shared, so anything created in between can attach to it first.
#    Refuse when the network exists and carries a container whose
#    `com.docker.compose.project` label is not $PROJECT, and refuse when the
#    membership or one of its labels cannot be read: an unreadable membership is
#    not proof of isolation. When the network does not exist yet nothing is
#    attached to it and Compose creates it for this project. This check narrows
#    the window between the preflight and the start; it is a read, not a lock.
# Capture the exit status and the diagnostic here too. Only the store's own
# not-found answer proves the network is absent; any other failure is refused
# before the start, never treated as an empty membership.
net_state_rc=0 net_detail=""
net_detail="$($ENGINE network inspect "$SHARED_NETWORK" 2>&1 >/dev/null)" || net_state_rc=$?
if (( net_state_rc != 0 )) && ! grep -qiE '(no such network|network .* not found|network .* does not exist)' <<<"$net_detail"; then
  detail="$(head -c 512 <<<"$net_detail" | tr '\n' ' ' | tr -s ' ')"
  echo "cannot inspect the shared network $SHARED_NETWORK before the start: the inspect failed (exit $net_state_rc)${detail:+: $detail}; refusing to start" >&2; exit 1
fi
if (( net_state_rc == 0 )); then
  members="$($ENGINE ps -a --filter "network=$SHARED_NETWORK" --format '{{.ID}}')" \
    || { echo "cannot list the containers attached to $SHARED_NETWORK; refusing to start" >&2; exit 1; }
  foreign=""
  while IFS= read -r cid; do
    [[ -n "$cid" ]] || continue
    label="$($ENGINE inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$cid")" \
      || { echo "cannot read the project label of container $cid on $SHARED_NETWORK; refusing to start" >&2; exit 1; }
    [[ -n "$label" ]] \
      || { echo "container $cid on $SHARED_NETWORK carries no com.docker.compose.project label; refusing to start" >&2; exit 1; }
    if [[ "$label" != "$PROJECT" ]]; then
      case " $foreign " in
        *" $label "*) ;;
        *) foreign="${foreign:+$foreign, }$label" ;;
      esac
    fi
  done <<<"$members"
  if [[ -n "$foreign" ]]; then
    echo "network $SHARED_NETWORK is shared with project(s) $foreign; refusing to start project $PROJECT" >&2
    exit 1
  fi
fi
make v1-up
# c2b-preflight:end (everything above this line is what the test executes)

# 3. Capture org A's credential and identity. `v1-bootstrap-pat` reads only the
#    private bootstrap directory; redirect it straight into a 0600 file so the
#    PAT never lands on a terminal, then delete that one-time file. It is this
#    checkout's private credential, not a canonical or shared one.
make v1-bootstrap-pat > "$STATE/a.pat"
chmod 600 "$STATE/a.pat"
rm -f "$BOOTSTRAP/bootstrap.pat"
#    The bootstrap one-shot printed org A's Organization and Agent UUIDs. Read
#    them from its logs; they are ids, not credentials. The project is named
#    explicitly so this never inspects another project.
$ENGINE compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
  logs --no-log-prefix bootstrap

# 4. Bootstrap a second tenant into a private PAT directory inside this checkout.
#    Run the same one-shot with the second-org guard asserted and a private PAT
#    directory, so org A's credential is not touched. IBEX_MEMORY_API_TOKEN is
#    cleared for this run on purpose: the installation has one memory service
#    token, already bound to org A, and the bootstrap refuses to bind one prefix
#    to a second organization. The AuthService credentials are cleared too
#    (ADR-0103): a service credential digest is globally unique and bound to one
#    organization, so org B must not reuse org A's values; this probe gives
#    org B its own probe PAT and needs no service credential.
install -d -m 700 "$STATE/org-b-bootstrap"
# A rootful engine (`sudo -n podman`) resets the environment at the sudo
# boundary, so the bootstrap override goes through the command sudo runs; the
# rootless form sets it directly. Both then run the same resolved-engine Compose
# invocation, so this bootstrap writes into the store the profile runs in.
if [[ "$ENGINE" == "sudo "* ]]; then
  tenant_b=(sudo -n env IBEX_V1_BOOTSTRAP_DIR="$STATE/org-b-bootstrap" podman compose)
else
  tenant_b=(env IBEX_V1_BOOTSTRAP_DIR="$STATE/org-b-bootstrap" $ENGINE compose)
fi
"${tenant_b[@]}" -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
  run --rm --no-deps \
    -e IBEX_MEMORY_API_TOKEN= \
    -e IBEX_AUTH_LIFECYCLE_TOKEN= \
    -e IBEX_AUTH_ISSUE_TOKEN= \
    -e IBEX_BOOTSTRAP_ALLOW_SECOND_ORG=true \
    -e IBEX_BOOTSTRAP_ORG_SLUG=c2b-probe-b \
    -e IBEX_BOOTSTRAP_ORG_NAME="C2B Probe B" \
    -e IBEX_BOOTSTRAP_USER_EMAIL=c2b-probe-b@example.invalid \
    -e IBEX_BOOTSTRAP_USER_NAME="C2B Probe B Owner" \
    -e IBEX_BOOTSTRAP_AGENT_NAME="C2B Probe B Agent" \
    -e IBEX_BOOTSTRAP_AGENT_SLUG=c2b-probe-b-agent \
    -e IBEX_BOOTSTRAP_PAT_NAME="C2B Probe B PAT" \
    bootstrap
#    This prints org B's Organization and Agent UUIDs and writes its PAT to
#    $STATE/org-b-bootstrap/bootstrap.pat. Every command in this procedure uses
#    the resolved `$ENGINE` (`podman`, or `sudo -n podman` for a rootful store);
#    there is no Docker fallback.
#
#    A rootful Podman store writes that file as root, so the copy below fails
#    with EACCES; run it as
#      sudo install -m 600 -o "$(id -u)" -g "$(id -g)" \
#        "$STATE/org-b-bootstrap/bootstrap.pat" "$STATE/b.pat"
#    in that case. A rootless runtime writes the file as the operator.
install -m 600 "$STATE/org-b-bootstrap/bootstrap.pat" "$STATE/b.pat"

# 5. Record the OBSERVED running per-service image ids and the source/build
#    record. This is required and is distinct from the declared inventory the
#    probe accepts: it is what the runtime is actually serving now.
# c2b-record:start

# Every step below runs after both tenants exist. From here on an abort must not
# leave the installation, its volumes, or the two PATs behind: a command that
# fails on its own (an unreachable engine, a full disk) must tear down too, not
# only the refusals that check a result explicitly. The ERR trap covers every
# command in the subshell; the refusals call the same function before exiting.
teardown_project() {
  if ! $ENGINE compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" down -v; then
    echo "teardown failed; run this by hand before leaving the host:" >&2
    echo "  $ENGINE compose -p \"$PROJECT\" -f \"$COMPOSE_FILE\" --env-file \"$ENV_FILE\" down -v" >&2
  fi
  rm -rf "$STATE" "$BOOTSTRAP"
}

(
set -e
trap teardown_project ERR
# An interrupted run does not fire the ERR trap: a scripted Ctrl-C or a
# `timeout` would leave the install and both PATs behind. The status is
# 128 + the signal number (130 for SIGINT, 143 for SIGTERM), so a wrapper can
# tell the two apart; both traps stay installed while ERR is suspended below.
trap 'teardown_project; exit 130' INT
trap 'teardown_project; exit 143' TERM
git -C "$CHECKOUT" rev-parse HEAD > "$STATE/source-head.txt"
git -C "$CHECKOUT" status --porcelain > "$STATE/source-status.txt"
$ENGINE compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
  ps --format json > "$STATE/running-services.json"
# Capture the container listing before the loop. Process substitution would hide
# a `ps` failure, and the loop would then record an empty or partial inventory as
# if it were the observed runtime.
running_ids=""
if ! running_ids="$($ENGINE compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" ps -q)"; then
  echo "cannot list the running project containers; refusing to record a partial image inventory" >&2
  # Refuse the record rather than record a partial inventory. This is a
  # refusal, not an abort: tear down before exiting.
  teardown_project
  exit 1
fi
: > "$STATE/running-image-ids.tsv"
while IFS= read -r container; do
  [[ -z "$container" ]] || $ENGINE inspect --format '{{.Name}}	{{.Config.Image}}	{{.Image}}' "$container" \
    >> "$STATE/running-image-ids.tsv"
done <<<"$running_ids"
cat "$STATE/source-head.txt" "$STATE/source-status.txt" \
  "$STATE/running-services.json" "$STATE/running-image-ids.tsv"

# 6. Declare an inventory file too if a manifest should accompany the evidence.
#    The evidence records only this file's digest and item count, never a value
#    from its contents: the observed runtime image ids above are the record of
#    what is actually running, and they stay in $STATE, not in the evidence.
$ENGINE compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
  images --format json > "$STATE/images.json"

# 7. Write the input file 0600. Substitute the four UUIDs noted above and the
#    edge origin printed by `make v1-up`.
umask 077
cat > "$STATE/input.json" <<JSON
{
  "edge_origin": "https://localhost:443",
  "ca_file": "$CA",
  "orgs": {
    "a": {"pat_file": "$STATE/a.pat", "org_id": "<org A id>", "agent_id": "<agent A id>"},
    "b": {"pat_file": "$STATE/b.pat", "org_id": "<org B id>", "agent_id": "<agent B id>"}
  },
  "inventory_file": "$STATE/images.json"
}
JSON

# 8. Observe. Run the probe from the designated checkout so its fixed
#    `dev-tool.sh v1 memory-http` adapter resolves the memory container by the
#    exported COMPOSE_PROJECT_NAME and the `memory` service through native
#    `podman`, never by Docker or the default project. The probe verifies both
#    credentials before any leg, then runs the write, search, chat, console,
#    skip, and auth legs. Exit 0 means all six passed; 1 means partial or
#    aborted (read the evidence); 2 is an input error.
# The probe's exit status is handled below, not an abort: suspend the ERR trap
# for this one command, or a documented exit 1/2 would tear the install down
# before the evidence is read. The INT/TERM trap above stays installed.
trap - ERR
set +e
python3 infra/scripts/probes/b2_probe.py "$STATE/input.json" 2>"$STATE/probe.err"
probe_rc=$?
set -e
trap teardown_project ERR
cat "$STATE/probe.err" >&2
(( probe_rc == 0 )) || echo "probe did not report a complete run (exit $probe_rc); read the evidence" >&2

# 9. Archive the non-secret preparation record beside the evidence, before
#    teardown deletes $STATE. Never copy $STATE itself: it holds a.pat and b.pat.
#    The observed runtime image ids are what the runtime actually served and
#    cannot be reconstructed from the declared inventory digest.
# The probe reports the run.json path; the records belong beside it.
EVIDENCE_FILE="$(sed -n 's/^c2b probe: .*evidence=//p' "$STATE/probe.err" | tail -1)"
if [[ -n "$EVIDENCE_FILE" ]]; then
  EVIDENCE="$(dirname "$EVIDENCE_FILE")"
  for record in inputs.json source-head.txt source-status.txt running-services.json running-image-ids.tsv images.json; do
    install -m 600 "$STATE/$record" "$EVIDENCE/$record"
  done
else
  # An input error (exit 2) writes no evidence and reports no path. Do not exit
  # here: the teardown below must still remove the project and the PAT state.
  echo "probe reported no evidence path (exit $probe_rc); no preparation record archived" >&2
fi
)
# c2b-record:end
```

Evidence is written under the **designated checkout's** `engineering/evidence/c2b/<UTC>-<short-sha>-<run-id>/` as
`run.json` and `run.md`, alongside `$STATE/inputs.json`, `source-head.txt`, `source-status.txt`,
`running-services.json` and `running-image-ids.tsv`. The run id is part of the directory name because it is unique
per run, so two runs that start in the same second cannot collide and overwrite each other's evidence; the
directory is created with `exist_ok=False` and both files with `O_EXCL` as a second guard. It records observed
values only: statuses, booleans, counts, ids, ranks, and digests. A
`complete` run is observation evidence for one disposable install, not a hosted, measured-SLO, or release-acceptance
claim. Copy the evidence directory into the canonical repository under the same path before you remove the checkout;
the checkout's uncommitted state is otherwise lost with it.

Teardown is explicit; the probe never stops anything, and it runs on both outcomes. On a complete run the preparation
records are archived beside the evidence first; on an input error (exit 2) there is no evidence directory, so skip the
archive and go straight to teardown. From step 5 onward every abort runs that same project-scoped teardown itself — the
inventory refusal calls it before exiting, and an `ERR` trap covers any command that fails on its own — so neither the
install nor the two PATs are left on the host. Either way, stop and **delete only the designated project**, then remove
the designated checkout. Never run this against a project, volume, network, or credential path you did not create for this
run:

```bash
$ENGINE compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" down -v
rm -rf "$STATE" "$BOOTSTRAP"
```

The preflight above refused to start if the shared network already existed, and the membership check immediately before
the start refused if it had appeared with another project attached, so Compose created the network for this project and
the project-scoped `down -v` removes it with the containers and volumes. Those checks are ordinary store reads, not
locks: they reduce, and do not eliminate, the chance that another project attaches to the network between the last check
and the start or the exec. The run depends on the operator's exclusive access to the install, as stated above. After
you have verified the evidence copy in the canonical repository, remove the source evidence directory from the
designated checkout — it is untracked, and `git worktree remove` refuses a dirty worktree. Then remove the checkout
with the same tool that created it — delete the dedicated clone's directory, or `git worktree remove "$CHECKOUT"`:

```bash
rm -rf "$CHECKOUT/engineering/evidence/c2b/<run-id>"
git worktree remove "$CHECKOUT"
```

Do not reuse the install or its volumes for another run or for any other purpose.

#### Integrated C2b/B2 journey (`make v1-journey`)

`make v1-journey` runs `infra/scripts/v1-b2-journey.sh`, a self-contained journey that starts an isolated
`v1-single-node` stack, drives the write → search → chat → console legs and a real second-organization tenant
boundary, and writes an evidence directory. It creates its own Compose project — default `ibex-b2-journey`, override
with `IBEX_JOURNEY_PROJECT` — and exports its own private bootstrap bind under the operator's state directory
(`<state>/ibex/journey-bootstrap/<project>`, never the profile's `infra/compose/v1-single-node/bootstrap/`). The
project name is validated and hashed for the project-scoped lock, which is acquired before the network, volume and
bootstrap probes and the owner marker and held through startup, the legs, teardown and the evidence write. A target
project with running or stopped containers is refused; a project that already has a Postgres volume is also refused
unless it is the journey's own default
project (reruns reuse that volume) or `IBEX_JOURNEY_ALLOW_EXISTING_VOLUME=1` explicitly allows reuse. An existing
`bootstrap.pat` or `org-b.pat` in the private bind is refused unless the `owner` marker names the same project. The
journey revalidates the fixed network membership and Postgres identity before the start and before the second-org
one-shot, and it refuses an existing stack it did not start.

It builds only the project-prefixed images its build services are missing (`IBEX_JOURNEY_BUILD=1` forces a build of all
build services), reusing a complete image set on rerun; `IBEX_V1_SKIP_BUILD=1` keeps `v1 up` from rebuilding behind
that check. Before the journey lock, credential preconditions, Compose render or any container work, it gates host
`MemAvailable` against the measured TEI peak (8,460 MiB, the cgroup peak recorded by the only full-profile pass,
`8acb84d5`) plus the application-plane reserve (2,048 MiB by default): 10,508 MiB by default, or
`IBEX_JOURNEY_MIN_AVAILABLE_MB`; the effective requirement, default and a possible override are recorded. A host
below the requirement writes `blocked-capacity` with the measured available kB, required kB, TEI estimate, reserve and
shortfall, and exits non-zero without taking the lock or starting a container; an unreadable `MemAvailable` writes
`blocked-memory-probe`. `--through chunk-A` verifies the stateful services and bootstrap/PAT ownership and exits
before TEI starts, so its pre-start requirement is the application-plane reserve alone (2,048 MiB by default; TEI
0 MiB). Above it the profile starts in six gated chunks: each chunk waits for readiness, samples cgroup
`memory.current`, and refuses to continue when available memory falls below the application-plane reserve (2048 MiB by
default, `IBEX_JOURNEY_RESERVE_MB` raises it and `IBEX_JOURNEY_RESERVE_REASON` records why). Chunk F must measure
every expected application-plane service (TEI excluded); a missing service marks the sample incomplete so the
published plane total and headroom stay unknown. TEI must stay within its documented footprint cap (8900 MiB,
`IBEX_V1_JOURNEY_TEI_MAX_MB`) and is forced through one real embed after startup.
A blocked run writes a specific `blocked-*` outcome (such as `blocked-precondition`, `blocked-capacity`,
`blocked-memory`, `blocked-network-plan`, `blocked-bootstrap-binds` or `blocked-evidence`) rather than a pass, and a
failed teardown is recorded and makes the exit non-zero.

`bash infra/scripts/v1-b2-journey.sh --through chunk-A` stops after the private bootstrap bind and PAT chunk for the
ownership checks without starting the application plane. Evidence is written to a uniquely reserved directory under
`engineering/evidence/c2b/<UTC>-<short-sha>-XXXXXX/` as `run.json` and `run.md`. `bash infra/scripts/v1-b2-journey.sh
render <evidence-dir>` re-renders `run.md` from `run.json` without starting anything; it refuses to overwrite an
existing `run.md` that differs from the current renderer unless `IBEX_EVIDENCE_REWRITE=1` is set. A partial or
blocked run records only the legs it reached and claims no planned journey capability when no leg ran. The historical
committed record `engineering/evidence/c2b/20261208T033335Z-8acb84d5f870/` remains untouched as historical pre-merge
evidence (its source commit is `8acb84d5`, not the merged head) and is kept byte-identical; it retains the legacy
`services RSS (bytes)` label, while the renderer labels new runs `services memory.current (bytes)`. The journey tests
pin that historical artifact's bytes and must not rewrite it. A harness-produced pre-start block at
`engineering/evidence/c2b/20261223T044746Z-6845c2586ebe-KBQDUD/` (source `6845c258`, dirty false) records this host's
`blocked-capacity` outcome without starting a stack. `engineering/evidence/c2b/README.md` lists the records and their
limits.
Aside from its temporary private directory, the host state it creates is the reserved evidence directory, the
journey's Compose project and volumes, the private bootstrap bind, and the project-scoped lock file; teardown stops
the journey's project and preserves its volumes.

---

## 4) Source Control → Artifact → Deployment Flow (High-Level)

### 4.1 Release policy versus verified evidence

The following are release-policy requirements, not evidence that the corresponding workflow exists in this baseline:

- `main` should remain deployable.
- A merge may trigger staging only through a verified workflow and artifact record.
- Production promotion requires an approved release and immutable digest.
- IBEX Console staging promotion additionally requires the authenticated browser gate in §1.1.

### 4.2 Artifact immutability

- Build produces immutable artifacts (container images + SBOM).
- Deployments reference images by digest (`sha256:...`), not mutable tags.

### 4.3 GitOps principle

- Desired deployment state is declared in Git.
- ArgoCD reconciles cluster state to Git state.
- For an actually configured GitOps workload, rollback is a Git revert + Argo sync. This document does not establish that such a workflow exists for console.

---

## 5) CI (Build + Test + Security + Artifact Production)

### 5.1 CI triggers

- On `pull_request`: run quality gates (no deployment).
- On merge to `main`: build + publish images + deploy to staging.
- On release tag (e.g., `v1.2.3`): build + publish + deploy to prod with progressive rollout.

### 5.2 Required CI gates (must pass)

**Code quality**

- Go: `golangci-lint`, `go test`, `go test -race` (critical services)
- Python: `ruff`, `mypy`, `pytest`
- TypeScript: `eslint`, `tsc --noEmit`, `vitest`

**Contracts**

- `buf lint`
- `buf breaking` against `main`
- codegen consistency check (fail if generated code differs from committed output policy)

**Security**

- secret scanning (gitleaks)
- dependency vulnerabilities (OSV/Dependabot/Trivy)
- SAST (semgrep baseline rules)
- container image scan (Trivy)

**Tests**

- unit tests always
- integration tests for services that touched DB/cache/queues (detect via path-based CI rules)

### 5.3 Artifact outputs

For each deployable service:

- container image (`ghcr.io/<org>/ibex-<service>:<sha>`)
- image digest pinned in deployment manifests
- SBOM (CycloneDX or SPDX)
- provenance (optional but recommended, e.g., SLSA attestation)

**Rule:** no deployment without security scanning and SBOM generation.

---

## 6) CD (Staging/Prod Promotion Strategy)

### 6.1 Deployment controller

- ArgoCD pulls from Git and applies Helm charts/manifests.
- Environments are separate Argo applications:
  - `ibex-staging`
  - `ibex-prod`

### 6.2 Promotion model

- Merge to `main` → staging deploy automatically
- Production deploys are triggered by:
  - a Git tag `vX.Y.Z` OR
  - a release PR merging `release/<version>` into `main` (team preference)

### 6.3 Progressive delivery strategies (per component)

#### Stateless services (proxy / auth / embedder / tokenizer-service / mcp-memory / memory / context / api / console)

Recommended rollout: **blue/green** or **canary** depending on risk. Exact service inventory:
[`services/README.md`](../services/README.md) (planning baseline).

**Default: Canary**

- Shift traffic gradually: `5% → 25% → 100%`
- Observe error rate + latency at each step
- Auto-rollback on regression thresholds

**When to use blue/green**

- When compatibility changes are risky
- When you want instant rollback by flipping traffic switch

**Rollback time target:** < 2 minutes for stateless services.

#### Worker service (Celery)

Workers do not serve user traffic directly; they process jobs.
Recommended rollout: **canary workers**

- upgrade 10% of workers first
- monitor task failure rate + DLQ depth
- then upgrade remaining workers

#### Stateful components (Postgres/Redis/ClickHouse/MinIO)

We prefer managed services in SaaS where possible.
If self-managed:

- upgrades are planned maintenance tasks
- rolling restarts only when safe
- backup verification required before any upgrade

---

## 7) Rollback Strategy (What Can and Cannot Be Rolled Back)

### 7.1 Stateless services

- For a deployed service with recorded release evidence, roll back by reverting Git desired state to the prior evidence-backed artifact/image digest and syncing the configured controller.
- For console, the rollback record must identify the prior evidence-backed artifact/digest; if no such artifact is verified, disable or remove the operator origin rather than claiming a rollback to an unverified build.
- Public documentation must remain independently available during an IBEX Console rollback or origin disablement.

### 7.2 Database migrations (forward-only)

**We do not auto-rollback schema migrations.**
Instead:

- schema changes must be backward compatible
- application rollbacks must still work with migrated schema

### 7.3 Expand/Contract migration discipline (mandatory)

To rename a column `old_name → new_name`:

1. Expand: add `new_name` (nullable)
2. Deploy app that writes both `old_name` and `new_name`
3. Backfill data in batches (worker job)
4. Deploy app that reads `new_name` only
5. Contract: drop `old_name` in later release

This is the only safe way to do schema evolution in zero-downtime systems.

---

## 8) Database Migration Procedures (Production Safe)

### 8.1 Migration rules (PostgreSQL)

**Rule A: Additive changes first**

- adding columns/tables/indexes is safe
- dropping/renaming requires a multi-step release plan

**Rule B: Index creation on large tables**

- use `CREATE INDEX CONCURRENTLY` for large tables
- do not block writes

**Rule C: Adding NOT NULL constraints**

- add nullable column first
- backfill in batches
- then add NOT NULL constraint

**Rule D: Foreign keys on large tables**

- add as `NOT VALID` first
- validate later:
  - `ALTER TABLE ... VALIDATE CONSTRAINT ...`

### 8.2 Migration runtime controls

- apply statement timeouts (`POSTGRES_STATEMENT_TIMEOUT_MS`)
- apply lock timeouts to avoid deadlocks
- run heavy backfills via worker jobs, not migrations

### 8.2.1 Memory HNSW: load-then-index for large backfills

Steady-state memory writes keep `idx_memories_embedding_hnsw` live (incremental graph updates).
For **large-tenant cold loads / migrations** (tens of thousands of embeddings or more), do **not**
drop the live index on a serving primary without a cutover plan.

**Preferred (offline / maintenance window):**

1. Take the memory write path offline (or divert traffic) for a maintenance window
2. Drop (or defer creating) `ibex_core.idx_memories_embedding_hnsw`
3. Bulk `COPY` / insert rows with embeddings
4. `CREATE INDEX` once with elevated `maintenance_work_mem` (and adequate `/dev/shm` in containers)
5. `ANALYZE ibex_core.memories`
6. Restore traffic

**Online alternative (requires rehearsal):** create a replacement index under a new name with
`CREATE INDEX CONCURRENTLY`, dual-read/validate recall+latency, then swap in a short lock window
and drop the old index — only after the replacement is proven on a staging clone of production
data. Do not leave search without an HNSW index on a live tenant.

Search latency after a correct HNSW build is comparable to incremental; the win is **build
wall-clock**, not query p95. See [ADR-0053](adr/0053-vector-store-abstraction.md) §11 and
`benchmarks/memory/` (`--index-build-mode bulk|incremental`).

### 8.3 Roll-forward fix strategy

If a migration is wrong:

- ship a new migration that fixes it
- do not attempt to roll it back automatically

---

## 9) Deployment Gates (SLO-based)

### 9.1 Canary gate metrics

During rollout, we check:

- error rate delta (service 5xx rate)
- latency delta (p95/p99)
- fallbacks increase (proxy fallback reasons)
- circuit breaker open rate (provider failures)
- queue growth (worker queues if changes affect async pipeline)

**Example automatic rollback triggers**

- error rate increases by > 2% absolute for 10 minutes
- p99 proxy overhead increases by > 20% for 10 minutes
- context assembly p95 exceeds 50ms for 10 minutes
- memory search p95 exceeds 100ms for 10 minutes
- DLQ depth increases above threshold rapidly

### 9.2 “Freeze deploy” conditions

Deployments are paused if:

- suspected tenant isolation issue
- auth bypass suspicion
- billing pipeline integrity issue
- data corruption suspicion

---

## 10) Secrets in Deployment (Never in Git)

### 10.1 Allowed secret delivery mechanisms

- Kubernetes ExternalSecrets Operator (recommended)
- HashiCorp Vault injection
- cloud-native secrets manager (AWS/GCP/Azure)
- sealed secrets (acceptable, but rotation harder)

### 10.2 Forbidden

- secrets in `values.yaml`
- secrets in `values-prod.yaml` committed to git
- secrets in Dockerfile build args
- secrets in CI logs
- secrets in GitHub Actions outputs

### 10.3 Rotation requirements

The supported v1 model is **one active credential value at a time** with no overlap window. Rotation is a coordinated recreation of every holder container with the updated configuration; the old value is invalid immediately. In the v1-single-node profile, run `make v1-up` after changing the env file so Compose recreates changed containers; plain `docker compose restart` does not apply env changes. Other deployments must recreate affected containers through their deployment tooling. See [runbooks/RUNBOOK-credential-rotation.md](runbooks/RUNBOOK-credential-rotation.md).

- Service-to-service tokens (`IBEX_AUTH_LIFECYCLE_TOKEN`, `IBEX_AUTH_ISSUE_TOKEN`, `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`, `IBEX_WORKER_ENQUEUE_API_TOKEN` / `IBEX_WORKER_ENQUEUE_CLAIM_KEY`, `IBEX_MEMORY_API_TOKEN`) are single active values; update all consumers and recreate their containers together with the updated configuration, and plan for rejected requests while the recreation is incomplete. Per-org AuthService credentials are stored only as SHA-256 digests in `ibex_core.service_credentials` (one active row per `(org, purpose)`; `IBEX_AUTH_*_TOKEN` is held by bootstrap and API, never Auth); rotate by updating the pair, rerunning bootstrap for that org, and recreating API/Auth together, and add per-org entries through `IBEX_API_AUTH_CREDENTIALS` when serving more than the bootstrap org (a non-empty map is exact-org-only and ignores the legacy pair, so include every served org; the legacy pair is used only when the map is empty). Per-agent context and worker memory credentials resolve in the default `db` mode through `ibex_core.lookup_agent_memory_credential` (ADR-0108): bootstrap reconciles the managed `memory-agent-service` row and seals the token into `ibex_core.agent_memory_credentials` under the dedicated `IBEX_MEMORY_CREDENTIAL_KEY` (separate from `IBEX_CREDENTIALS_MASTER_KEY`; held only by bootstrap, context, and worker). Context and worker select the exact `(org, agent)` row with no env map and no env/legacy fallback, and a missing/unreadable/tampered row fails closed with `memory_credential_unavailable` / `MemoryCredentialUnavailable`. Rotate an agent credential by generating a fresh entry with `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID`, replacing its entry in `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS`, and rerunning bootstrap (`make v1-up`): bootstrap updates the row's hash/prefix and re-seals, so the old token stops validating immediately. Agent archive/delete revokes tokens bound to that agent in the same transaction and the next bootstrap sweep deletes the sealed row; paused/suspended agents keep their managed token and sealed row (lookups return zero rows until reactivation). To rotate `IBEX_MEMORY_CREDENTIAL_KEY`, first compare the active rows in `ibex_core.agent_memory_credentials` (`SELECT org_id, agent_id, key_id FROM ibex_core.agent_memory_credentials ORDER BY org_id, agent_id;`) with `IBEX_BOOTSTRAP_MEMORY_CREDENTIALS` and generate a fresh map entry with `infra/scripts/gen-v1-memory-credential.sh ORG_ID AGENT_ID` for every active agent missing one (non-default active agents otherwise keep sealed rows under the old key); then set the new key/key-id, rerun bootstrap to re-seal all managed entries and the auto-minted default agent, then recreate context and worker with the new key; `bash infra/scripts/gen-v1-secrets.sh --force` preserves the key, and losing it makes every sealed row undecryptable (fail closed). Legacy `env` mode (`IBEX_CONTEXT_MEMORY_CREDENTIALS` / `IBEX_WORKER_MEMORY_CREDENTIALS` plus the single tokens) remains available in code for compatibility with its exact-key-only rule. See `runbooks/RUNBOOK-credential-rotation.md`.
- JWT signing keys: Auth has one active signing key and emits `kid=v1` today; Auth verifies only its single active public key. The API-local RS256 verifier checks `kid == JWT_KEY_ID` and accepts any matching key in a concatenated PEM, so **replace** the API public PEM with the single new public key and do **not append old keys** as a grace mechanism. There is no supported previous-key grace window or keyset; a coordinated Auth+API container recreation with the updated configuration is required, old tokens fail at Auth outside development, and existing sessions/refresh tokens require re-authentication. The supported v1-single-node profile configures JWT keys only as mounted file secrets (`infra/compose/v1-single-node/secrets/jwt_private.pem` and `jwt_public.pem`); its `.env` sets no inline JWT PEM variables. Mounted JWT key files need explicit recreation: `make v1-up` alone does not recreate on file-content changes; stop with `make v1-down` (volumes preserved), replace both files, then run `make v1-up` to create fresh containers. Other deployments whose container environment sets inline `JWT_PRIVATE_KEY_PEM`/`DASHBOARD_JWT_PUBLIC_KEYS_PEM` must update env/deployment config and recreate Auth and API through their own tooling; other deployments using file mounts must explicitly force-recreate after replacing files.
- Automatic 24h rotation, overlapping rotation, and zero-downtime keyset grace are **not implemented**; treat them as future work, not current deployment behavior.

---

## 11) Helm Chart Practices (Staging/Prod)

### 11.1 Values discipline

- `values.yaml` contains safe defaults
- environment overrides in `values-staging.yaml`, `values-prod.yaml`
- secrets referenced via external secret resources, not literal values

### 11.2 Resource requests/limits (mandatory)

Every service must define:

- CPU and memory requests
- CPU and memory limits
- liveness + readiness probes
- graceful termination period

### 11.3 Health probes

- `/health`: liveness, minimal dependencies
- `/ready`: readiness, verifies critical deps (DB/Redis/auth as applicable)

---

## 12) Release Versioning

### 12.1 Version semantics

- Services use semantic versioning (semver)
- Public REST API version in URL (`/v1`)
- Protobuf evolves additively (breaking changes require new package version)

### 12.2 Release tags

- `vX.Y.Z` is a release tag for the platform
- container images are built for each service with:
  - `:vX.Y.Z`
  - `:sha-<gitsha>`
- production should reference digests

---

## 13) Deployment Order (Critical Dependencies)

In environments where everything deploys together:

1. Infrastructure dependencies (if self-hosted):
   - Postgres, Redis, ClickHouse, MinIO
2. Auth service (needed by most services)
3. Memory + Context + Embedder (core platform)
4. Proxy (depends on Auth + Context)
5. Worker service (depends on Memory/Embedder/ClickHouse)
6. API server (management plane)
7. `services/console` (canonical authenticated operator application; deploy only after its artifact, runtime owner, and promotion evidence are verified)

The dashboard compatibility shell was retired by ADR-0090. `services/console` is the only operator deployment.

**Memory error-envelope rollout (P1-42):** deploy extraction workers carrying the dual-shape
409 reader (`services/worker/app/extraction/memory_writer.py`, which reads `error` first and
falls back to legacy `detail`) before upgrading the memory service. During the transition,
memory 409 responses retain the legacy top-level `detail` mirror alongside the canonical
`error` envelope; non-409 responses do not include it. Do not upgrade memory ahead of its
extraction workers.

**Important:** Many services can start without their deps (but not be ready).
Readiness probes control routing. Do not “hard fail” startup unless configuration is missing.

---

## 14) Operational Playbooks (Minimum)

### 14.1 Rollback playbook (stateless)

1. Identify the prior evidence-backed artifact/image digest for the affected service.
2. If console has no verified prior artifact/digest, disable or remove the operator origin and keep public documentation independently available; do not roll back to an unverified build.
3. Update Git desired state (Helm values or manifest) only when the prior artifact/digest is recorded.
4. ArgoCD sync, if a configured GitOps workload exists.
5. Confirm:
   - error rate back to baseline
   - latency back to baseline
   - fallbacks return to baseline
6. Write incident notes with:
   - rollback reason
   - metrics evidence
   - follow-up issue

### 14.2 Migration playbook

1. Ensure backups are current and verified (restore test periodically)
2. Apply expand migration
3. Deploy app version that dual-writes
4. Backfill with worker job
5. Deploy app version that reads new schema
6. Apply contract migration later

---

## 15) Deployment Verification Checklist

For any production deployment:

- [ ] All CI gates passed
- [ ] SBOM generated and stored
- [ ] Container scans pass (no critical CVEs or explicit exceptions documented)
- [ ] Migrations are backward compatible with rollback code
- [ ] Canary rollout configured
- [ ] Grafana dashboards and alerts updated
- [ ] Runbooks exist for new alerts
- [ ] Post-deploy smoke tests pass:
  - auth token validation
  - memory write/read basic
  - proxy request basic
  - authenticated IBEX Console browser promotion suite; do not substitute public-docs or compatibility-shell load

---

## 16) Smoke Tests (Post-deploy)

Minimum automated smoke tests:

1. `GET /health` and `GET /ready` for each service
2. Auth: create session token (staging only) and validate
3. Memory: write memory and retrieve it
4. Context: assemble context with minimal query
5. Proxy: proxy a “mock provider” request and confirm:
   - headers preserved
   - context injected
   - trace emitted
6. Worker: enqueue a small job and confirm it completes
7. IBEX Console: run the authenticated staging browser promotion suite; do not substitute a public-docs or compatibility-shell load check.

---

## 17) What This Document Does NOT Decide

Some deployment choices depend on org preference:

- managed vs self-hosted databases in SaaS
- exact progressive delivery tooling (Argo Rollouts vs native Kubernetes + metrics gate)
- SLSA provenance enforcement strictness
- whether to commit generated proto code vs generate in CI (ADR required)

---

Deployment is a safety system.
If we deploy quickly but unsafely, we are not moving faster —
we are accumulating irreversible risk.
