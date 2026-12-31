export type Status = 'IMPLEMENTED' | 'PROVISIONAL' | 'PROPOSED' | 'DEFERRED' | 'UNKNOWN'

export interface StatusMeta {
  label: string
  ledgerClass: string
  description: string
}

export const statusMeta: Record<Status, StatusMeta> = {
  IMPLEMENTED: {
    label: 'Implemented',
    ledgerClass: 'shipped-local',
    description: 'Implemented and locally evidenced. Not a claim of hosted, HA, or production readiness.',
  },
  PROVISIONAL: {
    label: 'Provisional',
    ledgerClass: 'provisional',
    description: 'A runtime seam or contract exists, but required evidence, review, or a gate remains open.',
  },
  PROPOSED: {
    label: 'Proposed',
    ledgerClass: 'design-intent',
    description: 'Specified or designed only. No runtime, benchmark, or acceptance evidence is claimed.',
  },
  DEFERRED: {
    label: 'Deferred',
    ledgerClass: 'deferred',
    description: 'Intentionally outside the current dependency set and gated behind a later decision.',
  },
  UNKNOWN: {
    label: 'Unknown',
    ledgerClass: 'unknown',
    description: 'The claim expired or the evidence is missing. Treat it as unverified.',
  },
}

export interface Capability {
  name: string
  status: Status
  detail: string
  href: string
}

/**
 * One capability row. The field names are stated once, in this labelled tuple,
 * instead of on every entry: the data is positional and `capabilities` rebuilds
 * the objects from it.
 */
type CapabilityRow = readonly [name: string, status: Status, detail: string, href: string]

const capabilityRows: readonly CapabilityRow[] = [
  ['Auth and proxy foundations', 'IMPLEMENTED', 'PAT and agent validation, permission bitmap, tenant-scoped middleware, policy snapshots, and fail-closed admission paths. Local evidence only.', '/docs/security/authentication'],
  ['Management API', 'IMPLEMENTED', 'Local organization, user, agent, token, provider credential, model policy, and rate-limit configuration APIs with tenant-scoped tests.', '/docs/api-reference/management-api'],
  ['Rate limiting', 'IMPLEMENTED', 'Hierarchical Redis sliding-window limits with organization and agent scope, runtime configuration, and outage behavior. Hosted HA remains open.', '/docs/proxy/rate-limiting'],
  ['Provider routing and fallback', 'IMPLEMENTED', 'OpenAI, Anthropic, OpenAI-compatible, and mock adapters; per-organization chains; circuit breakers; fallback headers. No hosted conformance matrix.', '/docs/proxy/provider-adapters'],
  ['Memory substrate', 'IMPLEMENTED', 'PostgreSQL and pgvector storage, dedup, conflict candidates, temporal reads, and a Redis hot cache. Typed lifecycle and deletion certification remain open.', '/docs/memory/overview'],
  ['Embedding model identity', 'PROVISIONAL', 'The embedding identity is recorded on every embedded row and configurable: the model id, plus the revision appended as @revision (for example bge-m3@r1) when IBEX_MEMORY_EMBEDDING_MODEL_REVISION is set, so two revisions of one model id cannot share an identity. The search fence must be given that full string and is off by default. It bounds only the vector channel: the full-text channels are not fenced, so a keyword hit recorded under another generation can still be returned. No re-embed path exists — no worker embedding task is registered, and there is no generation column or backfill task. Licence and model-revision fields are still unrecorded in the inventory for every model; BAAI/bge-m3 carries a weights revision only in the v1-single-node Compose file. The dev bundle runs deterministic stub geometry at an overridden dimension, so this is a configuration record, not a semantic-quality claim.', '/docs/architecture/status-and-evidence'],
  ['Context assembly', 'PROVISIONAL', 'Budget, retrieval, ranking, packing, formatting, and degradation exist. A shared caller token closes unauthenticated direct access; protected profiles verify the forwarded signed policy snapshot and bind principal fields, while per-user authentication, TLS, live revocation, and the deadline boundary remain open. The proxy binds the signed snapshot subject (trimmed user id, else token id; empty fails closed) and requires signed permissions equal to validated token permissions; policy key parsing enforces RSA >=2048 and unique normalized key ids.', '/docs/context/overview'],
  ['Ranking-quality benchmarks', 'PROVISIONAL', 'The published v1 gold set is twenty saturated queries, so its 1.0 scores measure corpus difficulty rather than ranking quality. The v2 mode comparison cannot separate graph suppression from reranking: full_graph equals hybrid_rerank because the expected memory must outrank the twin that suppression removes, so the removed document cannot move nDCG@10. A deterministic read-only derived provenance audit (`engineering/evidence/benchmark-provenance-audit.v1.json`, from `benchmarks/scripts/audit_benchmark_provenance.py`) can derive 152 of 153 run commits and 49 of 50 registered corpus identities from git history, but promotes 0 historic runs to recorded, leaving 151 unrecorded runs. No v2 number is published.', '/docs/intelligence/evaluation'],
  ['Extraction workers', 'PROVISIONAL', 'Batch extraction and a cassette-backed evaluation harness exist. Queue durability, live model quality, and exactly-once projection are not certified.', '/docs/intelligence/extraction'],
  ['MCP memory tools', 'PROVISIONAL', 'Search, write, and feedback tools exist. Audit is logging-first rather than evidence-grade.', '/docs/mcp/memory-server'],
  ['MCP operator gateway', 'IMPLEMENTED', 'Read-only metadata tools ship locally and default-off. PolicySnapshot evaluation requires configured signing keys (protected profiles), with descriptor-change re-verification and best-effort rich audit fields persisted when ClickHouse is configured (queue drops and failed inserts are not retried). Policy key parsing enforces RSA >=2048 and rejects duplicate normalized key ids and duplicate JSON properties; a positive IBEX_MCP_OPERATOR_POLICY_MIN_EPOCH requires configured policy public keys; #1715 validation parity maps unsupported algorithms and non-encodable key ids to ValueError, normalizes revoked ids, rejects invalid min epochs, and matches Go/context key-id shape, while the current slice accepts only bytes, bytearray, or memoryview envelope payload/signature (normalized to exact bytes; any other type is malformed) and requires a callable clock; no policy store, credential exchange, hosted support, or GAP-009 acceptance.', '/docs/mcp/operator-gateway'],
  ['Streaming hardening', 'PROVISIONAL', 'SSE forwarding, draining, and provider error normalization exist. Slow-client, bounded-buffer, leak, and long-running soak evidence remains open.', '/docs/proxy/provider-routing-and-resilience'],
  ['Budget, usage, and cost', 'PROVISIONAL', 'Durable hard-cap holds, rate cards, usage queries, and a local worker extraction usage-export outbox (ADR-0101) with exact query-level ClickHouse dedupe exist for eligible new hard_cap reservations with claim-time fields. ADR-0106 dispositions are accepted: legacy reservations without claim-time provenance are permanently excluded from usage-export events with no backfill, extraction export is anchored to a durable hard_cap reservation (orgs without an active period produce no event), proxy usage stays on the legacy UsageFactWriter, and provider-invoice actuals remain deferred (actual_cost_cents null, #859). Legacy metric/inspection SQL and comment correction (migration `000100`, sanitized counter), the extraction anchoring policy test/docstring, and ADR-0106 §4 pinned golden vectors `engineering/architecture-v2/contracts/budget-reservation-keys-v1-vectors.json` with namespace-separation tests `services/worker/tests/unit/test_budget_reservation_key_vectors.py` and `services/proxy/internal/http/budget_reservation_key_vectors_test.go` are implemented locally; provider-invoice reconciliation, broader rollout, and hosted evidence remain open.', '/docs/proxy/idempotency-and-budgets'],
  ['Evidence plane', 'PROVISIONAL', 'Outbox, default-off relay, fence checks, a durable cleanup obligation (`projection_cleanup_pending`, `000089`) with per-row batch isolation, cleanup-backlog gauge/counters and migrations `000090`–`000092`, and a ClickHouse pilot exist. The default proxy evidence acknowledgement remains `post_response`; `IBEX_PROXY_EVIDENCE_MODE=response_bound` adds a gated local synchronous durable-before-ack path for non-streaming chat (local PostgreSQL integration only; no hosted/HA). The sink is not a production acknowledgement authority. The cleanup-backlog gauge is persisted-flag only and per-process, not additive across replicas with overlapping allowlists.', '/docs/operations/evidence-and-relay'],
  ['Operator Console · live reads', 'PROVISIONAL', 'Canonical shell plus live overview, platform health, metadata-only trace exploration, the agent inventory, the memory index, the session ledger, the evidence summary, and the directive version timeline: 8 of 10 core surfaces (ADR-0089). Browser exposure is limited to the non-secret NUXT_PUBLIC_IBEX_ENV label, and upstream origins stay in the server-only BFF; the browser itself holds the session cookies login sets — HttpOnly access and refresh, plus the readable CSRF cookie — and the personal access token it types at login, which the page clears after the exchange and never stores. Operator-session API mutation routes exist for the agent lifecycle (activate, pause, archive) with owner/admin role in ibex_core.users + ORG_SETTINGS_WRITE, a per-action X-IBEX-Step-Up proof obtained from POST /v1/auth/step-up/session with the operator session and TOTP, CSRF origin/header enforcement, optional Idempotency-Key replay, and a same-transaction operator agent audit event. The Console BFF/UI exposes only those three agent lifecycle mutations through same-origin /api/operator/agents/{agentId}/{activate,pause,archive}: same-origin guard, required X-CSRF-Token, strict 6-digit {code} body, per-action step-up issuance before the mutation, optional Idempotency-Key, access+CSRF cookies only, no retry/refresh on 401, and no code/proof logging; every other Console data route remains read-only. A loopback live-stack e2e drives activate/pause/archive and a cross-tenant 404 against the stand-in, and a real two-organization reduced nondev stack mutation journey with TOTP enrollment/step-up, per-action audit rows and cross-tenant 404 at both BFF and API is recorded at engineering/evidence/p0-05/2026-12-30T21-53-05Z-nondev-two-org-mutation-journey/ (P0-05 satisfied; reduced-profile scope, no hosted/HA or write-gated surface promotion claim). No org switching or hosted two-tenant evidence. A Console session exists — login, refresh, and logout through the BFF — and a clean-browser journey proves it. A `401` read can still rotate the expired session server-side.', '/docs/operations/console'],
  ['Operator Console · preview tiers', 'DEFERRED', '2 core surfaces and 8 platform-tier surfaces remain preview designs. Labelled illustrative fixtures are permitted under ADR-0089 §4; no live claim is made.', '/docs/operations/console'],
  ['v1-single-node profile', 'IMPLEMENTED', 'One Compose project starts every required service behind an edge TLS terminator with one published port, digest-pinned dependencies, and a safe one-time identity bootstrap. Three one-shot gates run in order: migrate, provision, then bootstrap. Every application service connects on its capability login and every long-running service refuses to start on the owner or a superuser — ibex_bootstrap, ibex_auth, ibex_runtime (proxy, api, memory) and ibex_worker; only migrate and provision use the owner credential. Live-proven on 2026-11-15: all 13 health-checked containers healthy, no application connection is ibex, an unpinned cross-tenant read on ibex_runtime raises 42501, and a route-level cross-tenant request returns 403. That is a live cross-tenant read plus the integration suites, not a full acceptance suite. Hosted/HA operation, multi-user auth, a measured p99 SLO, a two-tenant browser journey, and full recovery acceptance remain open; committed same-host targeted PITR with post-restore organization isolation and a v0.1.10→head core-slice upgrade/rollback rehearsal are recorded, with no RPO/RTO claim. #1690 (`463373aef`) adds real-PostgreSQL capability-login startup tests for API, memory, and worker, the Compose capability-DSN guard in repo-guards/CI, and `TestServiceAccountGUC_DoesNotGrantBypass` proving the retired `app.is_service_account` GUC grants no bypass; full acceptance and the capacity-gated two-tenant journey remain open. Service image builds resolve SOURCE_DATE_EPOCH from the checked-out commit, rewrite file timestamps with rewrite-timestamp=true on a pinned Buildx/BuildKit builder, and remove wall-clock apt/dpkg logs and the ldconfig aux-cache; the executed reproducibility proof is recorded in engineering/evidence/reproducible-builds/proof-2026-12-31.json (same-archive scope; build-time apt-get upgrade remains an owner decision). Per-image release SBOMs are digest-bound and licence-stamped by infra/scripts/bind-release-sboms.sh and checked offline by infra/scripts/verify-release-image-sboms.sh with tests, but remain unsigned (D-A). Local cross-tenant suites executed on 2026-12-31 against disposable PostgreSQL 16 + Redis passed (engineering/evidence/p0-21/2026-12-31-local-cross-tenant-suites/: proxy 7 pass, API route tenancy 10 pass, memory isolation/RLS 12 pass); the supported-profile two-tenant browser acceptance stayed capacity-blocked that day (MemAvailable 6,454,648 kB vs 10,760,192 kB required), so P0-21 remains open and P2-07 partial.', '/docs/deployment/v1-single-node'],
  ['Production operations and recovery', 'PROPOSED', 'Default-off relay, restore building blocks, and release gates are partially prepared. No production origin, passing RPO/RTO target, full-profile recovery acceptance, or E1–E4 evidence. OSV waivers are dated with expiry/floor checks, Dependabot covers all eleven service Dockerfiles, and scheduled image refresh/scanning covers the ten Debian service images plus postgres without publishing.', '/docs/deployment/production-readiness'],
  ['DecisionService and GLiNER', 'PROPOSED', 'Design intent only. No runtime, contract, benchmark, registry, or acceptance evidence exists.', '/docs/architecture/status-and-evidence'],
  ['Graph, A2A, marketplace, sandbox', 'DEFERRED', 'Not current dependencies. Requires a separate gate, evidence, and ADR.', '/docs/architecture/status-and-evidence'],
]

export const capabilities: Capability[] = capabilityRows.map(
  ([name, status, detail, href]) => ({ name, status, detail, href }),
)

export interface Gate {
  id: string
  title: string
  status: Status
  summary: string
  evidence: string
}

/** One gate row, positional: [id, title, status, summary, evidence]. */
type GateRow = readonly [id: string, title: string, status: Status, summary: string, evidence: string]

const gateRows: readonly GateRow[] = [
  ['G0', 'Documentation and contract freeze', 'PROVISIONAL', 'Five contract shapes accepted 2026-10-10; four re-verified 2026-11-06, one lapsed 2026-11-10 and renewed 2026-11-11. Runtime seams remain provisional.', 'Review/expiry 2027-02-06 for all five shapes. idempotency-operation.v1 was not re-verified on 2026-11-06, lapsed on 2026-11-10 with no decision recorded, and was renewed by the owner on 2026-11-11 to the same date on the 2026-11-09 evidence packet plus the additive 409 IDEMPOTENCY_KEY_ERASED term (engineering/architecture-v2/33-idempotency-shape-lapse-record-2026-11-11.md). The nine provisional runtime rows were re-verified 2026-11-09 and carry 2027-02-06. Acting owner across all roles; no independent reviewer named. See the 2026-11-06 G0 review record.'],
  ['G1', 'Principal and tenant invariants', 'PROVISIONAL', 'Propagation, RLS, cache/search/analytics isolation, anti-enumeration, and fail-closed tests.', 'Contract shape accepted; runtime propagation and cross-tenant matrix remain open.'],
  ['G2', 'Errors and idempotency', 'PROVISIONAL', 'Transport mappings, body hashes, claim/finalize/replay/TTL/crash behavior.', 'PostgreSQL ledger evidence exists for bounded proxy, worker, and memory paths. Reconciliation and broader coverage remain open.'],
  ['G3', 'Provider and admission', 'PROVISIONAL', 'Immutable manifests, token fit, reservations, limits, reconciliation, no-provider-after-deny.', 'Adapters and budget holds exist locally. Hosted and reconciliation evidence remains open.'],
  ['G4', 'Evidence MVP', 'PROVISIONAL', 'Envelope, outbox, relay, dedupe/replay, redaction, retention, restore, event coverage.', 'Local outbox and default-off relay evidence. Production sink and hosted recovery remain open.'],
  ['G5', 'Request and streaming slice', 'PROVISIONAL', 'One measured provider path, separate Responses semantics, stable errors, accepted latency budget.', 'Local slice exists. No hosted/reference p99 run is published.'],
  ['G6', 'Typed memory and context', 'PROVISIONAL', 'Provenance, trust, PII/quarantine, operation status, deletion tombstone, typed manifest, fallback.', 'Memory substrate is locally evidenced. Typed lifecycle, revision ledger, and deletion certification remain open.'],
  ['G7', 'Read-only operator and MCP', 'PROVISIONAL', 'Versioned API, Console, diagnostics, read-only MCP, descriptor hashes, limits, stdio policy.', 'Read-only gateway shipped locally, default-off. Policy-store enforcement and durable audit remain open.'],
  ['G8', 'Operations and recovery', 'PROVISIONAL', 'Profiles, backups, restore, migrations, drain, capacity, incidents, key rotation, measured RPO/RTO.', 'Local operational building blocks and committed same-host targeted PITR plus core-slice upgrade/rollback evidence exist. Hosted/HA recovery and full recovery acceptance remain open; no RPO/RTO claim.'],
  ['G9', 'Governed side effects', 'PROPOSED', 'Operation intent/receipt, approval, exact tool descriptors, egress, credentials, isolated execution.', 'Specified only. No runtime or acceptance evidence.'],
  ['G10', 'Advisory intelligence', 'PROPOSED', 'Benchmark, pin, calibrate, shadow, canary, rollback, resource and isolation gates. No model authority.', 'Specified only. DecisionService and model registry do not exist.'],
  ['G11', 'Deferred extensions', 'DEFERRED', 'Graph, A2A, managed cloud, marketplace, broad guardrails, coding sandbox, extra providers.', 'Requires separate evidence and ADR.'],
]

export const gates: Gate[] = gateRows.map(
  ([id, title, status, summary, evidence]) => ({ id, title, status, summary, evidence }),
)

export interface Gap {
  id: string
  priority: 'P0' | 'P1' | 'P2'
  title: string
  disposition: 'Open' | 'Partial'
  detail: string
}

/** One gap row, positional: [id, priority, title, disposition, detail]. */
type GapRow = readonly [id: string, priority: Gap['priority'], title: string, disposition: Gap['disposition'], detail: string]

const gapRows: readonly GapRow[] = [
  ['GAP-001', 'P0', 'Cross-document status and claim conflicts', 'Partial', 'PostgreSQL claim/finalize paths cover bounded proxy, worker, memory, and agent-scoped management-API mutations, with one cross-language JCS request fingerprint shared through a zero-dependency `ibex_jcs` package (the context strict parser/normalizer delegates encoding to it, and the mcp-operator adapter uses it). Management-API mutation and ledger finalize commit in one transaction with the claim on a dedicated ledger pool, and memory create finalizes its ledger row inside the memory persist transaction (with an erased-row lock/marker and 503 rollback/release; an ambiguous committed transaction replays on retry); the shared Python ledger mirrors the Go claim/token validation and supports in-transaction prepare. Retention is legal-hold-aware with a partial retention index and INVALID-index guard (000085/000086), a bounded legal-hold lock timeout that returns 503, and read-only hold-aware inspection in both adapters. M2a (#1664 merged at `bd6f4691`) adds ADR-0104, migrations 000093-000096, the shared Go/Python claim-lease heartbeat wired for proxy chat, session termination, worker enqueue, memory create and management-API mutations, and configurable proxy lease `IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE` (default 2m); M2b (#1680 squash-merged at `c251fbf1380a607fee4f93dd4deee935fcf68795`) adds migration 000099 (`ibex_idempotency_reconcile` role granted only to `ibex_worker`, six SECURITY DEFINER functions), the worker reconcile task `ibex.worker.maintenance.reconcile_idempotency` with hooks only for `memory.create` and `management.agent.mutation` (release), attempts cap 5, backoff+jitter capped 1h, terminal retention default 720h, and a contract-registry event row (31 rows). Heartbeat remains in-process/event-loop-bound where applicable, and the reconciliation worker covers expired claims. Remaining residuals: ADR-0105 durable worker-enqueue outbox (replay identity/role/dispatcher) and deferred `worker.extraction.enqueue` reconcile hook; `chat.completion`/`session.terminate` remain uncertain-effect (reclaim-on-retry, not hooked); ClickHouse partition hold-unaware; broader task/memory lifecycle paths; claims-set owner named 2026-12-31 (Elshaday Mengesha / @Rick1330; 40-claims-set-owner-decision-2026-12-31.md); hosted/HA evidence excluded; independent reviewer (D1) unnamed.'],
  ['GAP-002', 'P0', 'Runtime authority propagation and budgets', 'Partial', 'RS256 policy snapshots and typed failures exist locally; protected profiles verify and bind the forwarded snapshot in context assembly. Merged #1688 binds proxy verification to the validated token subject and requires signed snapshot permissions to equal validated token permissions (mismatches map to existing `403 SNAPSHOT_SIGNATURE_INVALID`, no new error code); merged #1696 adds the RSA >=2048 floor to Go and mcp-operator key parsing and adds nil-modulus, duplicate normalized key-id, and exact duplicate JSON-property checks to Go `NewKeySet`/`ParseKeySetJSON` (the mcp-operator parser already rejected duplicate normalized key ids and duplicate JSON properties). Policy-bound budget/authority (general hard-cap budget exists under GAP-006), async continuation, live revocation, replay within the freshness window, and hosted evidence remain open.'],
  ['GAP-003', 'P0', 'Incomplete route, proto, event, and MCP registry', 'Open', 'The contract registry registers 83 routes, 21 gRPC methods, 8 MCP tools, and 31 events covering evidence-outbox, revocation, worker, memory-lifecycle, operator-events, directive, billing, ratelimit, and modelpolicy surfaces; remaining public and runtime surfaces are not complete.'],
  ['GAP-004', 'P0', 'Unmeasured latency SLOs', 'Partial', 'p99 ≤20 ms is a ratified warm target, not a measured hosted SLO. The PR-time Go gate is mean-based. Local latency harnesses record raw local-only evidence under engineering/evidence/latency-local/2026-12-31-proxy-context/; no published headline number is claimed, and the Go gate remains mean-based. No recent passing full-chat p99 run is published.'],
  ['GAP-005', 'P0', 'Tenant isolation, deletion, and evidence not proven end-to-end', 'Open', 'A local relay slice adds a tenant/agent allowlist (000087), a durable cleanup obligation (000089) with per-row batch isolation, and best-effort exact-key post-write fence compensation. A local observability follow-up (#1640) adds the cleanup-failure/recover-error counters, and a later local slice adds the persisted-flag cleanup-backlog gauge (`ibex_relay_cleanup_backlog_rows`), refresh-error counter, and migrations 000090-000092 (count helper, partial index, index guard); the gauge is persisted-flag only and per-process, not additive across replicas with overlapping allowlists. PR #1672 adds a gated local response-bound durable acknowledgement path (`IBEX_PROXY_EVIDENCE_MODE=response_bound`, default `post_response`; local PostgreSQL integration only; no hosted/HA). Acceptance (D11 open), atomic delete-versus-projection fencing, production deployment, and full-store coverage remain open.'],
  ['GAP-006', 'P0', 'Reservation, idempotency, and reconciliation not accepted', 'Partial', 'Bounded PostgreSQL holds exist for hard-cap periods; ADR-0101 adds a local durable worker extraction usage-export outbox with exact query-level ClickHouse dedupe for eligible new hard-cap reservations with claim-time fields. ADR-0106 dispositions are accepted: legacy reservations without claim-time provider/model/rate-card provenance are permanently excluded from usage-export events with no backfill, extraction export is anchored to a durable hard_cap reservation (orgs without an active period produce no event), proxy usage stays on the legacy `UsageFactWriter`, provider-invoice actuals are deferred (`actual_cost_cents` null), and the Go `chat:` and Python `extraction:` key schemes are disjoint. Implemented locally: legacy metric/inspection SQL and `000081` comment correction (migration `000100`, sanitized counter), extraction anchoring policy test/docstring, and ADR-0106 §4 pinned golden vectors `engineering/architecture-v2/contracts/budget-reservation-keys-v1-vectors.json` with namespace-separation tests `services/worker/tests/unit/test_budget_reservation_key_vectors.py` and `services/proxy/internal/http/budget_reservation_key_vectors_test.go`. Provider-invoice actuals, broader rollout, independent review, and hosted evidence remain open.'],
  ['GAP-007', 'P1', 'Typed memory lifecycle and revision ledger', 'Open', 'Historical candidate search and temporal reads are fenced. An internal append-only `memory_revision_ledger` (migration 000101) records supported lifecycle transitions and feeds operator history; typed provenance, checkpoints, an accepted revision-ledger contract, and direct-SQL completeness remain open.'],
  ['GAP-008', 'P1', 'Provider alias, capability, streaming, and usage semantics', 'Open', 'Capability manifest and conformance matrix remain open.'],
  ['GAP-009', 'P1', 'MCP and operator boundary mixed', 'Open', 'Read-only gateway exists locally and default-off. A local PolicySnapshot evaluator, descriptor-change re-verification, and best-effort rich audit fields are implemented (queue drops and failed inserts are not retried); key parsing enforces an RSA >=2048 floor and rejects duplicate normalized key ids and duplicate JSON properties, and a positive policy min epoch requires configured keys; #1715 validation parity maps unsupported algorithms and non-encodable key ids to ValueError, normalizes revoked ids, rejects invalid min epochs, and matches Go/context key-id shape, while the current slice accepts only bytes, bytearray, or memoryview envelope payload/signature (normalized to exact bytes; any other type is malformed) and requires a callable clock; a policy store, credential exchange, hosted support, and owner acceptance remain open, so GAP-009 remains open.'],
  ['GAP-010', 'P1', 'DecisionService, registry, calibration, benchmark do not exist', 'Open', 'Keep design-intent and gate at G10.'],
  ['GAP-011', 'P1', 'Backup, restore, migration, incident, and operator evidence incomplete', 'Partial', 'A default-off relay with a required tenant/agent allowlist (000087), a durable cleanup obligation (000089) with per-row batch isolation, a persisted-flag cleanup-backlog gauge (`ibex_relay_cleanup_backlog_rows`) with refresh-error counter and migrations 000090-000092 (count helper, partial index, index guard), and local fence evidence exist, with M0 shared role/fence authority in `packages/evidenceoutbox/relayfence` (#1662) and committed same-host targeted PITR and v0.1.10→head core-slice upgrade/rollback evidence. PR #1672 adds a gated local response-bound durable acknowledgement path (`IBEX_PROXY_EVIDENCE_MODE=response_bound`, default `post_response`; local PostgreSQL integration only; no hosted/HA). Cleanup remains non-atomic and flagged rows retry indefinitely on persistent failure; the gauge is persisted-flag only and per-process, not additive across replicas with overlapping allowlists. Acceptance (D11 open), production sink, a separate request-auth credential/operator surface, hosted recovery, and full recovery acceptance remain open.'],
  ['GAP-012', 'P2', 'Graph, A2A, marketplace, sandbox, and broad provider expansion', 'Open', 'Deferred until core gates pass.'],
]

export const gaps: Gap[] = gapRows.map(
  ([id, priority, title, disposition, detail]) => ({ id, priority, title, disposition, detail }),
)

/** One evidence fact row, positional: [label, value, note]. */
type EvidenceFactRow = readonly [label: string, value: string, note: string]

const evidenceFactRows: readonly EvidenceFactRow[] = [
  ['G0 contract shapes', '5', 'accepted 2026-10-10'],
  ['Open gaps', '12', '6 partial, 6 open'],
  ['Published p99 SLO', '—', 'no hosted/reference run; local harness evidence only'],
  ['License', 'Apache-2.0', 'self-hosted source'],
]

export const evidenceFacts = evidenceFactRows.map(([label, value, note]) => ({ label, value, note }))
