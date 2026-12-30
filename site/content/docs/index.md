---
title: Documentation
description: Build, operate, and verify IBEX Harness — an authenticated LLM proxy, persistent agent memory, and bounded context assembly.
audience: integrator
status: IMPLEMENTED
scope: shipped-local
verifiedDate: "2026-12-30"
sourceOfTruth: engineering/architecture-v2/00-status-and-evidence.md
---

Start with a local model request or [explore a sample session](/product/console) without installing anything. The public demo uses fictional data. Your own Console reads from the services you run.

## Choose your path

::card-group
::card
---
{"title":"Run it locally","to":"/docs/getting-started/quickstart","icon":"i-lucide-terminal"}
---
Boot dependencies, migrate, seed a PAT, and send a mock completion with the local provider.
::

::card
---
{"title":"Integrate the API","to":"/docs/api-reference/chat-completions","icon":"i-lucide-code"}
---
Chat completions, Responses, management routes, idempotency, and stable errors.
::

::card
---
{"title":"Understand the system","to":"/docs/architecture/overview","icon":"i-lucide-layout-dashboard"}
---
Services, request lifecycle, data model, and the trust boundaries between them.
::

::card
---
{"title":"Operate it","to":"/docs/operations/observability","icon":"i-lucide-activity"}
---
Metrics, traces, health checks, incidents, billing evidence, and limitations.
::
::

## What the platform does

| Layer | Responsibility | Start here |
| --- | --- | --- |
| **Identity** | Organizations, users, agents, PATs, permission bitmaps, provider credentials, operator sessions | [Auth](/docs/auth/overview) |
| **Edge** | OpenAI-compatible proxy, agent verification, rate limits, directives, sessions, provider routing, idempotency | [Proxy](/docs/proxy/overview) |
| **Memory** | Tenant-scoped writes, PII/quarantine, dedup, conflict candidates, pgvector search, feedback | [Memory](/docs/memory/overview) |
| **Context** | Budget, parallel retrieval, ranking, packing, safe formatting, bounded fallback | [Context assembly](/docs/context/overview) |
| **Intelligence** | Session extraction, embeddings, billing rollups, deletion orchestration, maintenance | [Workers](/docs/intelligence/workers) |
| **Operator surfaces** | Management API, Console, read-only MCP gateway, evidence relay | [Management API](/docs/api-reference/management-api) |

## Status at a glance

The single-node profile has a same-host point-in-time recovery rehearsal and a limited upgrade and rollback rehearsal. Hosted failover, clean-cluster recovery, measured recovery objectives and end-to-end tenant isolation still need acceptance evidence.

::status-badge{status="IMPLEMENTED"} **Implemented locally:** auth, proxy foundations, directives, sessions, idempotency, traces, the memory substrate, the embedder, the Management API, and a default-off read-only MCP operator gateway.

::status-badge{status="PROVISIONAL"} **Provisional:** context assembly, extraction workers, MCP memory tools, Console live reads, billing evidence, and the relay.

::status-badge{status="PROPOSED"} **Design only:** DecisionService, GLiNER, and governed side effects.

::status-badge{status="DEFERRED"} **Deferred:** graph memory, A2A, managed cloud, marketplace, and coding sandbox.

The authoritative table, acceptance rules, and open gaps live in [Status and evidence](/docs/architecture/status-and-evidence).

## How the request path fits together

```mermaid
flowchart LR
  Client["Agent or SDK"] -->|"PAT + agent id"| Proxy["LLM proxy"]
  Proxy -->|gRPC| Auth["Auth service"]
  Proxy -->|"limits, cache"| Redis["Redis"]
  Proxy -->|"sessions, directives"| PG["PostgreSQL"]
  Proxy -.->|"optional, bounded"| Context["Context assembly"]
  Context --> Memory["Memory service"]
  Memory --> PG
  Proxy -->|"mock or live"| Provider["LLM provider"]
  Proxy -.->|async| CH["ClickHouse traces"]
  Proxy -.->|"configured session evidence"| PG
  PG -.->|"optional relay"| Sink["Projection sink"]
  Worker["Workers"] --> Memory
```

The proxy is the critical path. Context retrieval is optional and must degrade rather than block inference. Identity checks fail closed; memory and context injection fail open to directive-only behavior.

## Verify before you trust

- [Status and evidence](/docs/architecture/status-and-evidence) — claim rules and current gates.
- [Production readiness](/docs/deployment/production-readiness) — what is missing before promotion.
- [Benchmarks](/benchmarks) — local measurements with workload and limitations attached.
- [Releases](/releases) — changelog history parsed from the repository.

Design rationale is not implementation evidence. When this documentation and the status ledger disagree, the ledger wins.
