---
title: Context
description: Budgeting, parallel retrieval, ranking, packing, formatting, and safe degradation for LLM context.
audience: architect
status: PROVISIONAL
scope: provisional
verifiedDate: "2026-11-05"
sourceOfTruth: services/context/README.md
---

Context assembly converts directives and retrieved memories into a bounded prompt package. The pipeline exists locally. Every RPC requires a shared caller token, so unauthenticated access is closed; protected profiles also verify the AuthService-signed policy snapshot forwarded by the proxy and bind the principal fields to it, while `PrincipalContext` itself remains unsigned. Per-user authentication, TLS, live revocation, and the accepted deadline boundary are not complete, so the service stays on loopback.

::page-status{status="PROVISIONAL" verified="2026-11-05" note="Protected profiles verify the signed policy snapshot; per-user authentication, TLS, live revocation, and deadline acceptance remain open"}
::

## Pages

- [Ranking and packing](/docs/context/ranking-and-packing) — retrieval deadlines, budget formula, scoring, DP/greedy packing, and formatting safety.

## Pipeline

```mermaid
flowchart LR
  Request["AssembleContext"] --> Budget["Budget"]
  Budget --> Retrieve["Parallel retrieval"]
  Retrieve --> Directives["Directive branch"]
  Retrieve --> Hot["Hot memory branch"]
  Retrieve --> Cold["Cold memory branch"]
  Directives --> Score["Score"]
  Hot --> Score
  Cold --> Score
  Score --> Pack["Bounded pack"]
  Pack --> Format["Escape + format"]
  Format --> Response["Context package"]
```

1. **Budget** — model capability catalog and a character/rune estimate. This is not exact tokenizer accounting.
2. **Retrieve** — directive Redis, hot memory, and cold semantic memory run in parallel with independent failure handling.
3. **Score** — interim similarity and confidence scoring; category half-lives are applied by the memory substrate.
4. **Pack** — bounded dynamic-programming knapsack with a greedy fallback.
5. **Format** — deterministic order and nonce-delimited, escaped memory serialization.

`retrieval_wall_ms = min(timeout_ms, deadline_ms)`. The defaults are 45 ms for retrieval and 40 ms for the gRPC deadline.

## Security boundary

::callout
---
{"type":"warning","title":"Caller authentication, not per-user authentication"}
---

  Every RPC requires exactly one `x-ibex-context-service-token` metadata entry matching the server's `IBEX_CONTEXT_GRPC_SERVICE_TOKEN`, and `principal_context` must be present with an `org_id` and `agent_id` equal to the request selectors. The server requires an explicit `IBEX_ENV`, refuses to start without a token, and refuses any non-loopback bind. In `staging` and `production` every request also needs the proxy-forwarded AuthService-signed `policy-snapshot.v1` envelope (`AssembleContextRequest.policy_snapshot`, field 14), independently verified against `IBEX_CONTEXT_POLICY_PUBLIC_KEYS`/`_FILE` (the same generated `policy_public_keys.json` as the proxy), `IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS`, and `IBEX_CONTEXT_POLICY_MIN_EPOCH >= 1`; it binds org/agent, snapshot id/digest, and permissions to the signed claims and binds a user `principal_id` to the signed subject, or a service `token_id` to the signed subject and `principal_id` to the signed agent (those caller-declared fields remain unsigned). Development with keys verifies it; development without keys preserves the legacy unsigned path. **Unauthenticated access is closed; the signed binding adds cryptographic principal binding in protected profiles.** The shared token is not per-user identity and `PrincipalContext` itself remains unsigned; without keys development still accepts unsigned assertions. Tenant isolation remains a proxy-side property, not a property of this service.

::

Keep `IBEX_CONTEXT_GRPC_ADDR=127.0.0.1:<port>`. There is no TLS, no per-user token validation, and no live revocation propagation; revocation and epoch configuration are read at startup, and rotating the caller token requires a coordinated restart of the proxy and context server. A valid signed snapshot can be replayed within its freshness window. Do not claim per-user authentication or tenant isolation at the context service; owner D6 decision, completion-matrix/ledger promotion, and S08 guard limits remain separate.

## Failure behavior

| Failure | Result |
| --- | --- |
| Directive lookup fails | Continue with memory branches |
| Hot or cold memory fails | Continue with available branches |
| Retrieval exceeds wall budget | Return partial or fallback context |
| Packing cannot fit | Greedy fallback, still bounded |
| Missing, duplicate, or wrong service token | `UNAUTHENTICATED`; the proxy falls back to directive-only with `X-IBEX-Context-Fallback: true` |
| Selectors disagree with the principal | `PERMISSION_DENIED`; the proxy falls back; zero downstream calls |
| Missing or invalid policy snapshot proof in a protected profile | `UNAUTHENTICATED`; the proxy falls back; zero downstream calls |
| Context service unavailable | Proxy proceeds with directive-only behavior |

Context degradation is a quality change, not an authorization change: the caller-token and selector checks run before any directive or memory read, so a failed assembly cannot widen visibility.

## Explicitly not implemented

- `SearchMemories` and `RecordMemoryFeedback` return `UNIMPLEMENTED` after authentication.
- The service token authenticates the caller, not the user; `PrincipalContext` itself remains unsigned, while protected profiles bind org/agent/snapshot/digest/permissions/subject to the verified signed policy snapshot (ADR-0102). Per-user validation, TLS, live key-revocation propagation, and replay within the freshness window are not implemented; development without policy keys keeps the legacy unsigned compatibility path.
- The character estimate is not a provider-exact tokenizer.
- There is no accepted hosted latency or quality benchmark for this service.
