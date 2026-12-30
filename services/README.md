# Runtime services

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](../engineering/architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

Deployable runtime components for IBEX Harness. This inventory describes the current repository, not a promise that every mounted route is production-certified. Use these status terms consistently:

- **Shipped:** implementation and local tests exist in the current source.
- **Mounted-but-provisional:** implementation is present, but hosted identity, deployment, rollout, or acceptance evidence is still open.
- **Deferred:** no current implementation should be assumed.

The public documentation site lives in [`site/`](../site/). The current capability boundary is the [status ledger](https://ibexharness.com/docs/architecture/status-and-evidence).

## Current services

| Directory | Runtime role | Current status |
| --- | --- | --- |
| [`auth/`](auth/README.md) | Go AuthService: token validation, agent validation, PAT lifecycle, provider-credential metadata, session/TOTP primitives, health and metrics | **Shipped**, with production topology and key-management gates |
| [`proxy/`](proxy/README.md) | Go LLM proxy: auth, rate limits, provider forwarding, context injection, streaming, traces, and health/metrics | **Shipped**, with provider/deployment evidence tracked separately |
| [`relay/`](relay/README.md) | Go evidence relay daemon: default-off outbox claim → authoritative PostgreSQL session fence check → tombstone-fenced projection delivery, with metrics and graceful drain | **Implemented locally, default-off**; no production sink, hosted/HA, or restore evidence (GAP-005/GAP-011 open) |
| [`api/`](api/README.md) | Python FastAPI management plane: tenant resources, tokens, providers, policies, billing/usage, legal holds, and operator reads/events | **Mounted and tested**; operator D1/D2/D3/D5 read slices are provisional |
| [`memory/`](memory/README.md) | Python FastAPI memory write, semantic search, hot-cache, feedback, PII, deduplication, conflict, labels, and vector persistence | **Shipped locally**; hosted rollout and later retrieval capabilities remain gated |
| [`context/`](context/README.md) | Python context assembly library/gRPC service: budgets, retrieval, ranking, packing, and degradation behavior | **Shipped for trusted-boundary use**; current gRPC caller authentication limitation is explicit |
| [`embedder/`](embedder/README.md) | Python embedding service with deterministic CPU stub, TEI GPU backend, hosted backend, probes, and cache | **Shipped/experimental by profile**; backend readiness depends on external service configuration |
| [`mcp-memory/`](mcp-memory/README.md) | Python MCP memory resource server with AuthService boundary, memory tools, metrics, and optional audit sink | **Shipped/partial**; default audit is logging-only unless ClickHouse is configured |
| [`worker/`](worker/README.md) | Python Celery extraction, organization deletion, billing reconciliation/rollups, dead-letter handling, maintenance, and scheduled tasks | **Mixed:** implemented task families are registered with no no-op/probe skeleton tasks; `embedding` and `mcp_audit` queues are reserved topology without registered default tasks |
| [`console/`](console/README.md) | Canonical Nuxt 4 + Nitro operator application and server-only BFF boundary | **Mounted-but-provisional:** 8 of 10 core read surfaces live across D1/D2/D3/D5 plus three agent lifecycle mutation routes; production identity and broader mutations remain gated |

### Current Console read inventory

The Console currently exposes **8 of 10 core surfaces as live** reads, still provisional:

| Domain | Live core reads |
| --- | --- |
| D1 | Overview and Platform health |
| D2 | Agents, Memories, Evidence, and metadata-only Explore/Trace |
| D3 | Session index and turn-to-trace ledger |
| D5 | Directive version timeline, live pointer, and per-version usage metadata |

The only Console writes are the three agent lifecycle mutation routes
(`POST /api/operator/agents/{agentId}/{activate,pause,archive}`), each guarded by an owner/admin session with
`ORG_SETTINGS_WRITE`, a per-action TOTP step-up via `POST /v1/auth/step-up/session`, CSRF/Origin checks, and an
optional `Idempotency-Key`; the API records a same-transaction operator audit event. Every other Console data route
remains read-only. [ADR-0107](../engineering/adr/0107-console-agent-lifecycle-mutations.md) amends ADR-0091;
`CONSOLE_READ_ONLY` stays reserved and ignored (no runtime flag), and P0-05 remains open pending real
two-organization mutation journey evidence.

Directive metadata reads are mounted, but directive text, diffs, promotion history, and directive
mutation/CRUD routes do not exist. Policies and Settings remain preview core surfaces; incidents, drift,
audit, budgets, analytics, providers, MCP tools, and access are preview platform surfaces.

## Planned or intentionally absent services

No separate intelligence, search, tokenizer, or graph service is currently required. Intelligence extends `worker/`, `api/`, and `console/`; retrieval extends `memory/`, `context/`, and `mcp-memory/`. A new service requires measured evidence, a tenancy/security review, and an ADR.

## Ownership and evidence

Every service README must link its source entry points, tests, configuration, and known limitations. A route, schema, fixture, or README is not deployment evidence. Preserve explicit `org_id` filtering even when PostgreSQL RLS is enabled, and prefer 404 anti-enumeration behavior for cross-tenant resources.
