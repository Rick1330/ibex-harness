# packages/

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](../engineering/architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

Shared libraries and contract artifacts (not deployable as standalone processes). Deployable runtimes live under [`services/`](../services/README.md).

This inventory reflects the package directories currently present in the repository. Existing packages are current/shipped unless explicitly marked otherwise; the separate planned section contains only packages that do not yet exist. Exact boundaries may change only with evidence and an ADR. See [Changing this inventory](#changing-this-inventory).

Scaffold guidance: [engineering/FILE_STRUCTURE.md](../engineering/FILE_STRUCTURE.md). Package boundary rules: [ADR-0020](../engineering/adr/0020-shared-package-boundaries.md).

---

## Shipped (Python)

| Directory | Role |
| --- | --- |
| `authclient/` | ValidateToken wire codec + insecure gRPC target guards for Python services (`services/memory`, `services/mcp-memory`). Extracted during milestone 3.C.5 because both services needed identical authclient wheel/Docker install paths; see PR #625. Used by `POST /v1/memories` auth boundary (3.C.5) and future MCP write tools (3.5). |
| `ibex_async_db/` | Shared libpq→asyncpg URL translation + TLS `connect_args` for SQLAlchemy + asyncpg (`services/worker`, `services/memory`). Package docs: [`ibex_async_db/README.md`](ibex_async_db/README.md). Extracted from duplicated worker/memory DB helpers during milestone 3.5.A.2; see PR [#673](https://github.com/Rick1330/ibex-harness/pull/673). |
| `ibex_jcs/` | Zero-dependency RFC 8785 (JCS) canonical JSON encoder shared by Python services and matching the Go `canonicaljson` bytes (`services/context`, `services/mcp-operator`, `services/api`, `services/memory`, `services/worker` through `ibex-idempotency`). Package docs: [`ibex_jcs/README.md`](ibex_jcs/README.md). Extracted from `ibex_idempotency` as GAP-001 follow-up. |
| `mcp_tool_descriptors/` | Shared contract gate for a published MCP tool surface (W5.5 / P0-14): the `mcp_tools.json` record format, the canonical title-free schema/description hashes, every drift rule, the atomic writer, path confinement, and the `--check`/`--update` CLI (`services/mcp-operator`, `services/mcp-memory`). Package docs: [`mcp_tool_descriptors/README.md`](mcp_tool_descriptors/README.md). Extracted from two near-identical service modules during milestone W5.5; each service keeps only its own server construction and record path. |

---

## Shipped (Go / shared)

| Directory | Role |
| --- | --- |
| `proto/` | Protobuf source of truth + buf codegen — [proto/README.md](proto/README.md) |
| `permissions/` | 64-bit permission bitmap ([ADR-0009](../engineering/adr/0009-permission-bitmap.md)) |
| `crypto/` | Approved cryptography — Argon2id PHC, random, constant-time compare ([ADR-0010](../engineering/adr/0010-cryptography-policy.md)) |
| `ratelimit/` | Org-level Redis rate limiting — `Limiter`, `RedisSlider` ([ADR-0015](../engineering/adr/0015-proxy-rate-limit-skeleton.md)) |
| `reqid/` | Request ID generation (UUID v7), context propagation ([ADR-0017](../engineering/adr/0017-request-id-strategy.md)) |
| `shutdown/` | Graceful shutdown coordinator for auth and proxy ([ADR-0018](../engineering/adr/0018-graceful-shutdown.md)) |
| `logger/` | Structured JSON logger with mandatory field schema ([AGENTS.md](../AGENTS.md) §10) |
| `telemetry/` | OpenTelemetry tracer/meter init, HTTP span middleware ([ADR-0019](../engineering/adr/0019-opentelemetry-provider-configuration.md)) |
| `metrics/` | Canonical Prometheus metric registry ([ADR-0021](../engineering/adr/0021-prometheus-metric-catalog.md)) |
| `config/` | Typed env loading with aggregated validation ([ADR-0020](../engineering/adr/0020-shared-package-boundaries.md)) |
| `apierror/` | Canonical HTTP/gRPC error codes and envelope ([ADR-0020](../engineering/adr/0020-shared-package-boundaries.md)) |
| `session/` | Session store contract (intentional multi-consumer API — [ARCHITECTURE_LAYERING.md](../engineering/ARCHITECTURE_LAYERING.md)) |
| `idempotency/` | Idempotency store contract (intentional multi-consumer API) |
| `directive/` | Directive resolver contract (intentional multi-consumer API; rollout helpers may extend this in Phase 4.5) |
| `injection/` | System-prompt injection strategies for chat messages ([ADR-0031](../engineering/adr/0031-system-prompt-injection.md)) |
| `authcache/` | Token validation LRU + bloom of invalids ([ADR-0028](../engineering/adr/0028-auth-cache-design.md)) |
| `revocation/` | Auth-cache revocation channel helpers ([ADR-0029](../engineering/adr/0029-token-revocation-propagation.md)) |
| `redissub/` | Shared Redis SUBSCRIBE helpers for revocation fan-out |
| `healthcheck/` | Shared `/health` and `/ready` probe framework ([ADR-0022](../engineering/adr/0022-health-check-contract.md)) |
| `provider/` | LLM provider abstraction and registry ([ADR-0025](../engineering/adr/0025-llm-provider-abstraction.md)); OpenAI + Anthropic adapters ([ADR-0040](../engineering/adr/0040-anthropic-provider-adapter.md)); capability registry; self-hosted adapter |
| `tokenizer/` | Per-family token counting registry ([ADR-0043](../engineering/adr/0043-tokenizer-registry.md)); tiktoken OpenAI families + claude estimate |
| `responsepipeline/` | Non-streaming chat response decode / stage pipeline / re-encode ([ADR-0044](../engineering/adr/0044-response-pipeline-non-streaming.md)); noop default, fail-open stages; optional `IBEXMetadataStage` embeds top-level `ibex` JSON (3.5.D.3) |
| `clickhouse/` | ClickHouse writer/DSN helpers for `llm_traces` ([ADR-0033](../engineering/adr/0033-clickhouse-schema.md)) |
| `chdsn/` | ClickHouse DSN flattening helpers |
| `circuitbreaker/` | Shared provider breaker (consecutive default + opt-in rolling window; [ADR-0076](../engineering/adr/0076-circuit-breaker-per-provider.md)); optional wrap for context Assemble deferred |
| `contextclient/` | Fail-open Go gRPC client for `ContextAssemblyService.AssembleContext` (3.5.D.1 / [ADR-0071](../engineering/adr/0071-context-grpc-degradation-deadline.md)): `Assemble` never returns a Go `error` (`Fallback` flag); default **45ms** `IBEX_CONTEXT_ASSEMBLE_TIMEOUT`; dial/wire in proxy bootstrap |
| `policysnapshot/` | Signed `policy-snapshot.v1` envelope contract (GAP-002 / owner decision record §2.1-2.2): JCS claims, RS256 issuer/verifier, key rotation/epoch, 30s mutation / 60s read freshness, 5s skew; AuthService authority. Package docs: [`policysnapshot/README.md`](policysnapshot/README.md) |
| `evidenceoutbox/` | 4.P.2 evidence-scoped transactional outbox + durable evidence writers (runs/spans/metrics/scores/directive/tool/session_events); relay with crash/replay; does **not** absorb model-policy or org-deletion publication |

---

## Complete current package coverage

Every current package directory has a package-level README with ownership, contract boundary, source entry points, and verification guidance. The following directories were previously omitted from the historical role table and are **implemented shared contracts**, not planned work:

| Package family | Directories |
| --- | --- |
| Python support | `apierror_py`, `authclient`, `ibex_async_db`, `ibex_jcs` |
| API/domain contracts | `apierror`, `billing`, `modelpolicy`, `policysnapshot` |
| Privacy and security | `privacyaudit`, `ssrf`, `crypto`, `permissions`, `authcache`, `revocation` |
| Runtime infrastructure | `config`, `healthcheck`, `logger`, `metrics`, `telemetry`, `shutdown`, `reqid`, `redissub` |
| Provider/context pipeline | `provider`, `tokenizer`, `contextclient`, `responsepipeline`, `circuitbreaker`, `directive`, `injection` |
| Data and evidence | `clickhouse`, `chdsn`, `evidenceoutbox`, `idempotency`, `ratelimit`, `session` |

The owning package README, tests, import graph, and consuming service are the authority for detailed behavior. Package presence is not hosted production evidence.

## Planned (redesigned roadmap)

Shared Go libraries previously listed here (`contextclient/`, `circuitbreaker/`) are now under **Shipped**. Remaining planned inventory is client SDKs / CLI below.

### Client SDKs / CLI (still planned)

| Directory | Role |
| --- | --- |
| `sdk-python/` | Python client SDK (planned) |
| `sdk-typescript/` | TypeScript client SDK (planned) |
| `sdk-go/` | Go client SDK (planned) |
| `cli/` | `ibex` CLI (Go) (planned) |

**TypeScript:** pnpm workspace members with a `package.json` (today `@ibex-harness/proto` for local codegen; future `sdk-typescript/`, shared UI tokens) live alongside Go packages. pnpm ignores directories without `package.json`.

---

## Changing this inventory

Packages are **open to change**. Adding, removing, renaming, merging, or splitting libraries — or moving logic between `packages/` and `services/` — is allowed when there is **strong evidence** (measured hot-path cost, clearer module boundaries, duplicated crypto/auth logic, proto ownership, etc.).

Prefer:

1. **Evidence** — why the current boundary fails (import cycles, latency, duplicated secrets handling, unclear ownership)
2. **Reasoning** — tradeoffs vs extending an existing package
3. **An ADR** — especially for new shared contracts, crypto, auth, provider boundaries, or anything multiple services will import
4. **README + roadmap updates** — keep this file and milestone references aligned with the decision

Do not invent a new top-level package for one-off service helpers; keep those under `services/<name>/internal` (Go) or the service’s private modules (Python) until a second consumer and an ADR justify promotion.
