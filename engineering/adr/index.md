---
title: Architecture Decision Records
description: Decision records for IBEX Harness — auth, proxy, memory, context, evidence, and operations.
audience: contributor
---

# Architecture Decision Records

Each ADR captures a decision, its context, consequences, and its own status. Browse the records in this directory through ADR-0108.

Decision records are not implementation evidence. A record can be **Proposed**, **Accepted**, **Rejected**, or **Superseded** while the runtime remains provisional or absent. The authoritative runtime claim is the [status ledger](../architecture-v2/00-status-and-evidence.md).

Notable records:

- [ADR-0108](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0108-db-distributed-agent-memory-credential-lookup.md) — DB-distributed per-agent memory credential lookup: sealed rows in `ibex_core.agent_memory_credentials`, an `ibex_context` capability login with EXECUTE on `lookup_agent_memory_credential`, a dedicated `IBEX_MEMORY_CREDENTIAL_KEY`, and `db` credential sources for context and worker. **Proposed**; owned credentials remain recoverable with the key, and served scopes are app-level policy, not a confidentiality boundary.
- [ADR-0107](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0107-console-agent-lifecycle-mutations.md) — authorize only Console agent activate/pause/archive mutations: verified operator session, owner/admin role, `ORG_SETTINGS_WRITE`, session-bound TOTP step-up, CSRF, and same-transaction append-only audit. **Accepted**; amends ADR-0091 and ADR-0103's lifecycle purpose scope.
- [ADR-0106](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0106-gap-006-usage-export-dispositions.md) — GAP-006 usage-export dispositions: permanently exclude legacy reservations without provenance, anchor extraction export to durable `hard_cap` reservations, defer provider-invoice actuals, pin the disjoint proxy/worker key schemes, and keep proxy usage on the legacy writer. **Accepted**.
- [ADR-0105](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0105-worker-enqueue-durable-outbox.md) — atomically finalize the worker-enqueue idempotency ledger with a durable PostgreSQL outbox row and dispatch asynchronously; at-least-once dispatch with explicit uncertain-effects limits. **Accepted**.
- [ADR-0104](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0104-idempotency-lease-heartbeat-and-reconciliation.md) — shared claim-lease heartbeat capability, configurable proxy ledger lease, server-assigned operation scopes, and the reconciling/failed_terminal expiry policy with a scoped reconciliation worker. **Accepted**.
- [ADR-0103](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0103-per-org-service-credentials.md) — per-org, purpose-bound AuthService credentials and exact per-org/per-agent memory credential lookup. **Accepted**.

- [ADR-0102](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0102-principal-context-policy-snapshot-binding.md) — bind context assembly to the AuthService-signed `policy-snapshot.v1` envelope forwarded in `AssembleContextRequest.policy_snapshot` (field 14) instead of adding a second principal-signing contract; protected profiles verify and fail closed. **Proposed**; owner D6 decision, completion-matrix/ledger promotion, and S08 guard limits remain separate.
- [ADR-0101](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0101-worker-usage-export-outbox-and-query-dedupe.md) — settle worker extraction usage and a dedicated PostgreSQL usage-export outbox event atomically; deliver through a least-privilege reconciler; deduplicate ClickHouse usage facts exactly at query semantics. **Accepted**.

- [ADR-0100](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0100-debian-runtime-base-for-go-services.md) — use digest-pinned Debian 13 trixie-slim for the auth, proxy, and relay runtime stages after Alpine v3.25 had no fixed official multi-arch arm64 BusyBox; add ca-certificates/wget and strip setuid/setgid bits. **Accepted**.
- [ADR-0099](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0099-tool-call-egress-control.md) — control what memory leaves through a tool call: fail-closed argument check, per-tool memory scope with default deny, sensitivity labels at write time, and a disclosure ledger the erase receipt covers. **Proposed**; six decisions are open.
- [ADR-0098](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0098-remove-forgeable-service-bypass.md) — remove the forgeable service-account bypass: `current_user = 'ibex_service'` replaces the client-writable flag, `ibex_service` loses `BYPASSRLS`, and four capability roles plus five `SECURITY DEFINER` readers replace ambient cross-tenant reach. The tenant selector remains a transaction-local GUC.
- [ADR-0097](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0097-v1-supported-profile.md) — the v1.0 supported profile: single-node self-hosted Compose, its component and transport contract, the dependency matrix, and the exclusions.
- [ADR-0096](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0096-context-grpc-caller-authentication.md) — caller authentication for context assembly: shared service token, principal-bound selectors, memory-hit tenant validation, loopback-only plaintext.
- [ADR-0095](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0095-retrieval-and-agreement-metrics.md) — nDCG@k, tail-extrapolated RBO, and Cohen's kappa defined once in `services/memory/app/eval`. The benchmark (5.C.2)
  and the shadow path (5.C.3) will adopt them; the v1 benchmark metrics remain until then.
- [ADR-0094](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0094-bounded-lineage-and-conflict-suppression.md) — depth-capped lineage traversal in SQL, and unresolved-conflict suppression keyed on pending escalations across search, hot cache, and context assembly.
- [ADR-0093](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0093-cross-encoder-rerank-as-relevance.md) — cross-encoder rerank replaces the relevance component, default off, degrades to the fused order.
- [ADR-0092](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0092-hybrid-retrieval-rrf-admission.md) — hybrid retrieval: RRF decides admission, composite scoring decides presentation, default off.
- [ADR-0089](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0089-product-shape-and-console-scope.md) — memory/context product shape, Console core/platform tiers, preview policy, and packaging.
- [ADR-0088](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0088-console-nuxt-shadcn-vue-migration.md) — Console migration to Nuxt 4 + shadcn-vue with a same-origin BFF.
- [ADR-0087](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0087-public-site-nuxt-docus-migration.md) — public site migration to Nuxt 4 + Docus.
- [ADR-0086](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0086-mcp-operator-gateway.md) — read-only MCP operator gateway, local and default-off.
- [ADR-0085](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0085-evidence-relay-daemon-and-session-fence.md) — evidence relay daemon and session fence.
- [ADR-0084](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0084-g0-principal-agent-binding-and-idempotency.md) — G0 principal, agent binding, and idempotency contract.
- [ADR-0071](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0071-context-grpc-degradation-deadline.md) — context deadlines and degradation.
- [ADR-0060](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0060-memory-service-tenant-isolation.md) — memory tenant isolation.

Numbers are not contiguous; ADR-0036 and ADR-0037 are not published.

## Conventions

- ADRs live in `engineering/adr/`.
- Keep the decision, alternatives, and consequences explicit.
- Do not rewrite an accepted decision silently. Supersede it with a new record.
- Link runtime evidence to the status ledger, not to the ADR alone.
