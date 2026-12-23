# IBEX Harness — Testing Strategy

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

## 1) Purpose

IBEX Harness is a distributed, security-sensitive system with:

- strict multi-tenancy requirements,
- a latency-critical proxy path,
- complex ranking / scoring algorithms,
- async background processing,
- and multiple languages/services.

This testing strategy defines **what we test, how we test it, and what “done” means** from a correctness and reliability perspective.

**Core goal:** Prevent “it works on my machine” and “tests passed but production broke” by ensuring we test:

- real infrastructure behavior (DB/cache/queues),
- contract compatibility between services,
- failure modes and degraded modes,
- performance regressions in hot paths,
- tenant isolation invariants,
- security invariants.

---

## 2) Testing Principles (Non‑Negotiable)

### P1 — Test behavior, not implementation

Tests must verify externally observable behavior and invariants. Avoid tests that break under harmless refactoring.

### P2 — Integration tests use real dependencies

We test against real PostgreSQL (with pgvector), Redis, ClickHouse, MinIO where relevant.
Mocks are acceptable **only** for:

- external third-party APIs (LLM providers, GitHub, Slack),
- CPU-heavy ML models (in unit tests only),
- deterministic simulation of rare failures (time, network).

### P3 — Failures are first-class

For each feature, test both:

- the happy path, and
- explicit failure and timeout paths (auth down, Redis down, context assembly timeout, etc.)

### P4 — Multi-tenancy is tested explicitly

Tenant isolation is not “assumed.” It is verified by tests that attempt cross-tenant access in:

- PostgreSQL queries
- Redis key usage
- ClickHouse query filtering
- API endpoints

### P5 — Hot paths get performance tests

Proxy and context assembly changes require:

- a micro-benchmark (Go benchmark / Python perf test where applicable), or
- a load-test scenario in staging (k6).

### P6 — Tests must be deterministic enough to trust CI

Flaky tests erode trust and will be treated as failures.
If a test flakes twice in CI, it becomes a “stop the line” issue.

---

## 3) Test Pyramid and What Goes Where

### 3.1 Unit Tests (≈70%)

**Goal:** Validate business logic and algorithms in isolation.

Examples:

- memory scoring formula correctness
- token bucket math and edge cases
- session state machine transitions
- directive DAG rules
- validation logic
- error mapping to API responses

### 3.2 Integration Tests (≈20%)

**Goal:** Verify service logic against real infrastructure boundaries.

Examples:

- PostgreSQL RLS behavior with real transactions
- pgvector similarity queries with filters
- Redis rate limiting Lua scripts are atomic under concurrency
- ClickHouse inserts + queries match expected retention/partition behavior
- worker retry + idempotency correctness

### 3.3 E2E Tests (≈10%)

**Goal:** Verify the most critical user flows end-to-end.

Examples:

- console authenticated shell → context/overview/health → operator events; Track D journeys are enabled only when their API contract is implemented
- SDK initializes → creates session → makes proxied LLM call → memory written → memory retrievable
- directive promotion gated by regression suite

Only critical flows; E2E tests are the slowest and most fragile.

---

## 4) Tooling (by language / layer)

### Go (proxy, auth, CLI)

- Unit tests: `go test ./...`
- Assertions: standard library `testing` + `testify` allowed
- Race detection: `go test -race` required in CI for core services
- Benchmarks: `go test -bench . -benchmem` for hot paths
- Integration: `testcontainers-go` (Postgres, Redis)

#### Auth repository coverage (MF-019)

`services/auth/internal/repository/` is SQL against Postgres with RLS. **Unit coverage on
that package is expected to stay low** because faking `database/sql` (sqlmock) does not
exercise real queries, indexes, or tenant isolation. Treat repository correctness as an
**integration-test requirement**:

```bash
go test -tags=integration ./services/auth/...
```

Do not add sqlmock-based repository unit tests. Cover constructors, pure helpers, and
error mapping in unit tests; cover SELECT/INSERT/UPDATE/RLS paths under `-tags=integration`.

#### Session store coverage after sqlmock removal (MF-006)

`packages/session` no longer uses go-sqlmock. Happy-path and tenant isolation scenarios live
in `//go:build integration` tests against real Postgres. Fine-grained SQL error branches that
sqlmock previously forced (commit fail mid-tx, lock query fail, etc.) are **not** all mirrored
as unit tests — unit coverage keeps constructor/validation/`begin` failures via a closed DB
(`store_unit_test.go`). Prefer extending integration tests when a new error branch is
security- or correctness-critical.

Weekly (Monday) CI also runs `go test -race -tags=integration` for proxy/auth/
session/directive (see `.github/workflows/integration-race.yml`).

### Python (FastAPI services, workers, algorithms)

- Unit tests: `pytest`
- Async tests: `pytest-asyncio`
- Property-based: `hypothesis`
- Integration: `testcontainers-python` (Postgres, Redis, ClickHouse, MinIO)
- Coverage: `coverage.py` (line + branch preferred)

### TypeScript (console, SDK)

- Unit tests: `vitest`
- Component tests: React Testing Library
- E2E: `playwright` (preferred) or Cypress (acceptable)
- Type-level checks: `tsc --noEmit` is required CI gate

### Load / Performance

- `k6` for load testing critical endpoints (proxy, search, context)
- Optional: `vegeta` for pure HTTP load spikes

### Contract / Schema

- Protobuf linting + breaking change detection: `buf`
- OpenAPI validation: generated from FastAPI; snapshot testing of the spec

---

## 5) Test Environments

### 5.1 Local

- fastest developer loop
- can run unit tests and lightweight integration tests
- should use Docker for dependencies

### 5.2 CI (Pull Request)

- deterministic environment
- runs:
  - lint
  - typecheck
  - unit tests
  - integration tests (subset)
  - contract checks
  - security scanning
- should complete in ~10–20 minutes

### 5.3 Staging

- production-like environment
- runs:
  - full integration suite
  - E2E flows
  - load tests
  - chaos experiments (optional but recommended)

---

## 6) Service-by-Service Testing Requirements

### 6.1 Proxy Service (Go) — Critical Path

**Primary risks:**

- latency regressions
- streaming correctness
- goroutine leaks
- auth bypass
- rate limiting atomicity
- context injection correctness under timeouts

**Unit tests must cover:**

- request parsing and normalization
- header handling (agent_id/session_id required rules)
- circuit breaker state machine (closed → open → half-open)
- fallback behavior:
  - context assembly timeout ⇒ directive-only context
  - auth service down ⇒ cached claims path
  - Redis down ⇒ local conservative rate limiter
- streaming:
  - provider sends chunks faster than client reads (backpressure handling)
  - client disconnect mid-stream
  - provider disconnect mid-stream
  - correctness of accumulated final response vs streamed chunks

**Integration tests must cover (real Redis):**

- rate limit Lua script atomicity under concurrency:
  - N concurrent requests must never exceed allowance
- token validation cache correctness:
  - bloom filter negative should reject quickly
  - revocation propagation invalidates cache within target window

**Performance tests required:**

- benchmark for:
  - “auth cache hit” request path
  - “context assembly success” request path (with mocked upstream provider)
- regression thresholds (example):
  - p95 proxy overhead must not exceed 20ms in local perf benchmark
  - allocations/op in hot handler must not increase by >20% without justification

**Special test: goroutine leak detection**

- run `-race` in CI
- add a test that runs streaming handler repeatedly and checks:
  - goroutine count stabilizes (no growth)
  - context cancellations stop background tasks

---

### 6.2 Auth Service (Go) — Security Critical

**Primary risks:**

- incorrect permission enforcement
- token hashing bugs
- timing leaks (non-constant comparisons)
- revocation not propagating
- key rotation / signing-key mismatch breaking tokens

**Unit tests must cover:**

- token generation constraints (length, prefix)
- hashing verification (Argon2id parameters, correct verify behavior)
- permission bitmap:
  - set/clear/test bits
  - reserved bits remain unused
  - permission checks are constant-time where appropriate
- JWT:
  - signed token verifies with public key
  - expired token rejected
  - single-active-key rotation contract:
    - current signing key issues and verifies tokens; Auth verifies only its single active public key
    - token with mismatched `kid` is rejected
    - API-local verifier accepts a token verified by any key in a concatenated public-key PEM when `kid` matches `JWT_KEY_ID` (`services/api/tests/unit/test_session_stub_rs256.py::test_verify_rs256_ok_and_multi_key_rotation`); this is not a supported previous-key grace window, and operators replace the PEM with the single new key rather than appending old keys
    - rotation is a coordinated recreation of holder containers with updated configuration; tests do not expect a supported previous-key grace window

**Integration tests must cover:**

- token stored in PostgreSQL can be validated end-to-end
- revocation:
  - revoke token, ensure proxies reject within propagation SLA
  - ensure revoked token cannot be used even if previously cached

**Security-specific tests:**

- ensure no endpoint returns token plaintext except on creation
- ensure logs never include token values (log scrubbing tests)

### 6.2.1 Proxy auth middleware (Go)

**Primary risks:**

- bypassing auth on protected routes
- fail-open when auth is unavailable
- bearer token leakage in logs
- cross-tenant scope on org-scoped paths

**Unit tests must cover:**

- bearer header parsing (missing, malformed, valid)
- middleware with mock `TokenValidator` (401/403/503/200)
- minimal stable error envelope JSON

**Integration tests must cover:**

- proxy + real auth gRPC + Postgres
- valid / invalid / revoked PAT
- org path mismatch → 403
- chat route requires `ProxyChatCompletion`
- auth stopped → 503 on protected routes

---

### 6.2.2 Proxy request normalization (Go)

**Primary risks:**

- parsing message content into logs
- accepting unbounded bodies before 1.2.3 limits
- bypassing auth and parsing unauthenticated bodies

**Unit tests must cover:**

- valid OpenAI-shaped JSON
- invalid/truncated JSON, non-array `messages`, non-object message elements
- httptest: auth + valid JSON for a registered mock model → 200; unregistered model → 501; auth + bad JSON → 400

**Integration tests must cover:**

- authenticated valid JSON (registered mock model) → 200
- authenticated valid JSON (unregistered model) → 501 `PROVIDER_NOT_CONFIGURED`
- authenticated malformed JSON → 400 `INVALID_JSON`

---

### 6.2.3 Proxy input validation and error envelope (Go)

**Primary risks:**

- unbounded bodies before `MaxBytesReader`
- inconsistent error shapes across routes
- missing `X-IBEX-Agent-ID` allowing anonymous agent attribution
- logging message content during validation failures

**Unit tests must cover:**

- `internal/validation` — model/messages/roles/temperature/max_tokens; header UUID; multi-error aggregation
- middleware — 413 Content-Length, 415 Content-Type, response headers
- envelope — `field_errors`, optional `docs_url`

**Integration tests must cover:**

| Case | Expected |
| --- | --- |
| Valid JSON + headers (registered mock model) | 200 |
| Valid JSON + unregistered `model` | 501 `PROVIDER_NOT_CONFIGURED` |
| Missing `model` | 400 `VALIDATION_ERROR` + field `model` |
| Body > 1 MiB | 413 `PAYLOAD_TOO_LARGE` |
| Wrong Content-Type | 415 `UNSUPPORTED_MEDIA_TYPE` |
| Missing / invalid `X-IBEX-Agent-ID` | 400 validation |
| Malformed JSON | 400 `INVALID_JSON` |
| Invalid path `org_id` | 400 before auth |
| 401/400/501 responses | `X-Request-ID`, `X-Trace-ID`, `X-Response-Time` present |

CI: required `security-integration` job (M1.5.1 SEC matrix in `proxy_security_sec*_test.go`); informational `proxy-auth-smoke` for broader proxy integration coverage.

**Shared whole-body caps (Management API, memory, MCP memory, MCP operator — D-S8 / P2-09):**

Unit coverage must assert a body just under the configured cap is accepted and one just over returns
`413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with the standard envelope and exactly one `X-Request-ID` matching
`error.request_id`; a declared `Content-Length` over the cap is rejected without reading the body; a chunked body with
no `Content-Length` is counted and rejected at the same cap; accepted bodies are replayed unchanged; bodyless safe
methods and SSE responses are unaffected; invalid/negative/conflicting `Content-Length` returns
`400 VALIDATION_ERROR` (`"Invalid Content-Length header"`); no body/content is logged. MCP memory and enabled-operator tests
must prove unauthenticated oversized requests on protected `/mcp` paths return `401` (BearerAuth outer) while
authenticated oversized `/mcp` requests return `413`; probe routes are not bearer-protected and receive the body cap
(always for MCP memory; for the operator only when enabled), while a disabled operator serves probes/metrics with no
body cap. Config tests cover the defaults and overrides: API 128 KiB (`IBEX_API_MAX_REQUEST_BODY_BYTES`) with
2 MiB for rate-card versions (`IBEX_API_MAX_RATE_CARD_VERSION_REQUEST_BODY_BYTES`), memory 256 KiB
(`IBEX_MEMORY_MAX_REQUEST_BODY_BYTES`), MCP memory 128 KiB (`IBEX_MCP_MAX_REQUEST_BODY_BYTES`), MCP operator 16 KiB
(`IBEX_MCP_OPERATOR_MAX_REQUEST_BODY_BYTES`), and each docs-base variable for `docs_url`.

---

### 6.3 Memory Service (Python) — Data Integrity + Isolation

**Primary risks:**

- cross-tenant leakage
- deduplication false positives causing data loss
- pgvector query correctness with filters
- conflict resolution correctness
- PII / injection quarantine rules

**Unit tests must cover:**

- normalization + hashing rules:
  - whitespace normalization stable
  - identical semantic content with different whitespace hashes consistently
- dedup pipeline:
  - exact duplicate returns 409 (or “skip” depending endpoint)
  - near-duplicate triggers conflict detection workflow
- PII detection classification boundaries (at least regression tests on known samples)
- injection risk scoring gating:
  - score > threshold ⇒ status quarantined
  - quarantined memories never returned in default search

**Integration tests (real Postgres w/ RLS) must cover:**

- RLS is enforced:
  - attempt to query with wrong org_id context yields no rows
  - ensure connection pool resets org context per transaction
- vector search + filters correctness:
  - category filters applied correctly
  - tags filtering uses correct AND semantics
  - status filtering excludes deleted/archived as expected
- pgvector index usage:
  - ensure query plan uses ivfflat when appropriate (optional explain plan assertion)

**Cross-tenant test suite (mandatory):**

- create two orgs, two agents, write memory in org A
- attempt reads/search from org B must return:
  - 404 for direct lookup by ID (not “found but forbidden”)
  - empty set for searches
- validate Redis keys are namespaced:
  - ensure memory cache entry is stored under `{org_id}:...` key prefix

---

### 6.4 Context Assembly Engine (Python gRPC) — Algorithmic Correctness

**Primary risks:**

- ranking algorithm regressions
- budget overflow / context window exceeding provider limits
- unstable ordering causing nondeterministic behavior
- timeouts not honored (proxy must not stall)

**Unit tests must cover:**

- budget computation:
  - reserves correct response budget
  - enforces buffer
  - fails loudly if directive alone exceeds budget
- ranking formula:
  - weights sum to 1.0 (validate)
  - missing signals handled (null last_accessed_at)
  - tie-breaking deterministic (e.g., stable sort by memory_id)
- packing logic:
  - greedy algorithm behavior:
    - skip oversized memory and continue (or explicitly stop) — whichever spec chooses
  - ensures output token count <= budget
- injection ordering:
  - directive before memories
  - procedural before declarative before episodic
- fallback behavior:
  - cold retrieval timeout ⇒ hot only
  - hot retrieval failure ⇒ cold only
  - both fail ⇒ directive + history only

**Property-based tests (Hypothesis) must cover invariants:**

- **Invariant A:** assembled context token count never exceeds budget
- **Invariant B:** output ordering stable given same inputs
- **Invariant C:** increasing similarity of one memory never decreases its rank (monotonicity)
- **Invariant D:** if a memory is pinned, it is always included unless directive+history already consumes full budget

**Integration tests must cover:**

- gRPC interface compatibility with proxy client
- deadline enforcement:
  - server respects request deadline and returns partial context instead of hanging

---

### 6.5 Embedder Service (Python) — Determinism + Batching

**Primary risks:**

- nondeterministic embeddings across runs
- batching causing out-of-order output mismatch
- max length handling errors

**Unit tests must cover:**

- identical text yields identical embedding (within float tolerance)
- batching:
  - input list order preserved in output embeddings
  - mixed-length inputs handled correctly
- truncation/chunking rules for over-length inputs are explicit and tested

**Integration tests must cover:**

- service handles concurrency: many clients calling /embed in parallel
- queue/batching flush behavior respects time threshold and size threshold

---

### 6.6 Worker Service (Python Celery) — Idempotency + Retry Discipline

**Primary risks:**

- duplicate processing on retry causing duplicate memories/billing
- stuck tasks not visible
- DLQ not working
- partial failures leaving inconsistent state

**Unit tests must cover:**

- tasks are idempotent given idempotency key
- retry policies:
  - transient errors retry
  - validation errors do not retry
- failure handling:
  - task fails, goes to DLQ after max retries
  - DLQ metrics updated

**Integration tests must cover:**

- real Redis Streams / broker:
  - publish job, worker consumes, acknowledges
- worker crash simulation:
  - kill worker mid-task, ensure task re-queued and not double-applied

---

### 6.7 Console (Nuxt 4 + Nitro) — UX + Error Discipline

**Primary risks:**

- server/client boundary violations (SSR and hydration)
- missing loading/empty/error states
- token handling mistakes (XSS/CSRF)
- incorrect caching and stale data
- a live surface silently falling back to fixture data

**Unit/component tests must cover:**

- each “data view” renders:
  - loading state
  - empty state
  - error state
  - success state
- critical components: memory list, session replay, directive diff view
- surface status parity and the preview fixture policy (`pnpm --filter @ibex/console check:surfaces`)

**E2E tests must cover (Playwright):**

- fail-closed live reads and legacy redirects
- every preview surface renders a persistent `Illustrative preview` banner
- mobile navigation, keyboard navigation, and WCAG 2.2 AA checks
- required once the owning contract lands: login and refresh, agent detail, session replay, memory search in the UI

---

## 7) Contract Testing

### 7.1 Protobuf (gRPC contracts)

- All `.proto` files:
  - linted by `buf lint`
  - breaking changes detected by `buf breaking` against main branch
- Generated code must be consistent:
  - CI runs “generate” and fails if there are uncommitted diffs in generated outputs

### 7.2 REST API (OpenAPI)

- FastAPI OpenAPI spec must be stable:
  - snapshot testing of the OpenAPI JSON for `/v1` (allow additive changes)
  - breaking changes require:
    - API version bump
    - explicit migration notes

---

## 8) Test Data Strategy

### 8.1 Isolation

- Tests must not depend on global mutable state
- Integration tests:
  - each test uses a unique org_id
  - each test runs in a DB transaction and rolls back, OR truncates tables safely

### 8.2 Fixtures

- Use explicit factories:

  ```text
  create_org()
  create_user()
  create_agent()
  create_memory()
  ```

- Fixtures must be deterministic and minimal

### 8.3 Golden datasets

For algorithm tests (ranking/drift), maintain a small canonical dataset:

- fixed inputs
- expected ordering / score ranges
- used for regression detection

---

## 9) Performance and Load Testing

### 9.1 Proxy load tests (k6)

Scenarios:

- steady RPS with mixed models
- burst traffic (spike tests)
- streaming heavy sessions
- degraded Redis mode

Pass/fail examples:

- p95 total overhead < 10ms (proxy-only distribution guidance) — see [ADR-0034](../engineering/adr/0034-performance-methodology.md)
- p99 overhead < 20ms (Phase 2 gate; mock provider)
- error rate < 0.5% (excluding deliberate throttling tests)

### 9.2 Context assembly perf

- benchmark ranking with 100 candidates
- benchmark packing + formatting
- enforce p95 < 50ms on representative workload

### 9.3 Memory search load

- search with 1M+ memories in table (synthetic)
- ensure query latencies remain under targets
- verify pgvector index settings (lists/probes) under load

---

## 10) Failure Testing / Chaos (Staging)

Recommended weekly experiments:

- kill Redis primary
- introduce 500ms latency to embedder
- kill ClickHouse
- simulate Postgres failover
- drop network between proxy and context service briefly

Expected outcomes:

- system degrades gracefully (no total outage except unavoidable dependencies)
- security always fails closed (no accidental access granted)

---

## 11) Flaky Test Policy

A flaky test is a failure.

Procedure:

1. Mark test quarantined only if it blocks the entire pipeline and fix is non-trivial
2. Create an issue immediately
3. Fix within 48 hours
4. Remove quarantine

Never ignore flakes. Flakes create blind spots where real regressions slip through.

---

## 11.1) Regression tests on bugfixes

**Policy (OpenSSF Silver `regression_tests_added50`):** At least **50%** of bugfix pull requests that change production behavior must add or extend an automated regression test that would have failed before the fix. Prefer a unit or integration test at the failing boundary (auth, tenant isolation, proxy routing, parsing). Document exceptions in the PR Testing section with rationale (e.g. ops-only docs, flaky infra fixed by config).

---

## 12) Coverage Policy

Coverage is a signal, not a goal — but we still enforce minimums:

- Go merged profile (unit + integration), **hand-written scope only**: **≥ 80%** via `infra/scripts/coverage-gate.sh`
- **Excluded from gate:** `packages/proto/gen/go/**` (generated protobuf). Contract tests remain in `packages/proto/`.
- Go packages (`packages/*`, excluding gen): ≥ 90% statement coverage
- Go middleware/store/grpc internals: per-package thresholds in [AGENTS.md](../AGENTS.md) and [TESTING_STRATEGY](./TESTING_STRATEGY.md) coverage tables
- Python: ≥ 85% for algorithms and security-related code
- TypeScript: ≥ 70% for core UI logic; E2E covers critical flows

See [TEST_ARCHITECTURE.md](roadmap-archive/legacy-roadmap/phase-1-core-platform/test-architecture.mdx) for layout, fixture inventory, and tier policy.

### Codecov (CI)

The `coverage` job uploads Go coverage to [Codecov](https://codecov.io/gh/Rick1330/ibex-harness) on every PR and `main` push (`codecov/codecov-action@v5`, flags `go,unit,integration`). Unit and integration profiles are merged into `coverage-go-merged.out`; the gate filters out `gen/go` before enforcing 80%.

| Language | When | Tool | Flag | Report file |
| --- | --- | --- | --- | --- |
| Go | Now | `go test -coverprofile` | `go` | `coverage-go-unit.out` |
| Python | Phase 2+ (`services/memory`) | `pytest --cov --cov-report=xml` | `python` | `coverage-python.xml` |
| TypeScript | Phase 4 (`services/console`) | package-defined lint/typecheck/unit/contract/browser commands | `typescript` | package-defined artifacts |

Repo root [`codecov.yml`](../codecov.yml) ignores `packages/proto/gen/go/**`, sets patch target 80%, and project target **80%** on meaningful code. The `coverage` job runs `infra/scripts/coverage-gate.sh` on the merged profile and **fails CI** when hand-written coverage is below 80%.

More important than line coverage:

- branch coverage for decision-heavy code
- property-based tests for algorithmic invariants
- integration test breadth for multi-tenancy

---

## 13) “What Must Not Be Mocked” List (Hard Rule)

These components must be tested against real implementations in integration tests:

- PostgreSQL RLS behavior (never mock)
- Redis Lua rate limiting (never mock)
- pgvector similarity query execution (never mock)
- token revocation propagation behavior (never mock)
- session checkpoint storage and retrieval (never mock)

You may mock:

- upstream LLM provider responses (OpenAI/Anthropic)
- third-party webhooks (GitHub/Slack)
- optional external notifications (email/SMS)

Do **not** use sqlmock for `packages/session` or `services/auth/internal/repository`
store paths — prefer `//go:build integration` with real Postgres (see §4 Go / MF-019).

---

## 14) CI Test Stages (Recommended)

### Stage A: Fast checks (every PR)

- lint + format
- typecheck
- unit tests

### Stage B: Integration subset (every PR)

- Postgres + Redis integration tests
- contract checks (buf + OpenAPI snapshot)

### Stage C: Full suite (merge to main / nightly)

- full integration tests including ClickHouse/MinIO
- E2E tests (Playwright)
- load tests (k6) (nightly or weekly)

**Implemented split (2026-11-01):** Stage A/B run on PRs, path-filtered by area. Stage C runs on every push to `main` and nightly at 03:00 UTC through `.github/workflows/ci.yml`; `go-fuzz`, `e2e-smoke-p3-memory`, `e2e-smoke-p35`, `verify-phase25`, `memory-security-integration`, `security-integration-p35`, `worker-integration`, `relay-integration`, `mcp-operator-integration`, and `idempotency-conformance` are main/schedule-only. `ci-gate-nightly` aggregates them. A PR can run the full matrix with **Actions → CI → Run workflow** and `force_full=true`.

---

## 15) Test Checklist Per Feature (Definition of Done)

Every feature PR must include:

- [ ] Unit tests for the core behavior
- [ ] Tests for failure modes
- [ ] Integration tests if DB/cache/queue behavior involved
- [ ] Tenant isolation tests if any data access involved
- [ ] Contract tests if interfaces changed
- [ ] Performance tests if hot path changed
- [ ] Documentation updates if behavior changed

---

This testing strategy is the enforcement mechanism that makes IBEX Harness safe to build quickly with AI assistance. If you skip tests, you are not moving faster — you are borrowing time from the future at compounding interest.

## 16) IBEX Console assurance gates

`services/console` is the only canonical operator product. The commands below exist in `services/console/package.json`:

```bash
pnpm --filter console lint
pnpm --filter console typecheck
pnpm --filter console test
pnpm --filter console test:e2e
pnpm --filter console test:e2e:live
pnpm --filter console check:surfaces
pnpm --filter console build
```

`test:contract`, `test:a11y`, `test:visual`, and `test:e2e:smoke` are planned gates; they have no package script yet and must not be presented as runnable.

The gates must cover four roles across at least two tenants: login, refresh, revocation and re-authentication; organization switching and server-derived scope; context/overview/platform-health reads; query persistence; permission/step-up states; CSRF/CORS/cookie behavior; and cross-tenant negative cases. Contract checks snapshot OpenAPI, verify generated-client freshness, validate runtime DTOs and SSE envelopes, and exercise cursor/filter semantics without claiming routes that are not mounted.

Browser and quality gates must include keyboard and screen-reader-visible status changes, axe results, light/dark and responsive visual baselines, loading/empty/partial/stale/degraded/forbidden states, hostile prompt/tool/HTML/Markdown rendering with no script execution, authenticated cache isolation (`no-store` and no cross-role/tenant reuse), SSE reconnect with `Last-Event-ID`, deduplication, slow-client buffering and drain, and p50/p95/p99/page-load/SSE-memory performance budgets. Staging promotion is blocked unless these reports, immutable artifact identity, rollback evidence, and named owners are present.

## 16) Operator Platform Release Evidence

Track P, D, and E use an evidence-producing definition of done. Every operator milestone must identify its API/schema contract, tenant and permission matrix, golden fixture, loading/empty/error/partial states, accessibility checks, performance budget, failure behavior, rollback, and report artifact.

### Required Console environment

The Console suite must run against the chosen server-capable operator topology or a separately deployed BFF/API/SSE origin. A static documentation-site smoke test is not Console E2E evidence. CI installs pinned Playwright browsers and provisions deterministic API, Postgres, Redis, ClickHouse, object-storage, and identity fixtures. Do not use contract doubles for PostgreSQL RLS, Redis Lua rate limiting, pgvector queries, or token-revocation propagation; limit doubles to dependencies whose production semantics are not under test (deterministic unit behavior and bounded external-failure scenarios only).

### Required journey matrix

Playwright covers four roles and at least two organizations: login/refresh/revocation, organization scope, Explore query persistence, trace progressive disclosure, memory/context evidence, deletion preview, incident lifecycle, directive preview/approval, cost alert/hard-cap denial, SSE reconnect, keyboard navigation, screen-reader-visible status changes, and safe rendering of hostile prompt/tool content.

### Contract and data-plane checks

CI snapshots OpenAPI and SSE envelopes, generates the TypeScript client, runs old/new compatibility fixtures, validates cursor pagination and filter-before-page semantics, proves outbox duplicate/replay behavior, validates checkpoint joins, and checks redaction/deletion across every store.

### Non-functional and recovery checks

Performance reports include p50/p95/p99, query latency, page load, SSE memory, queue lag, DB pool, error rate, and cost. Staging runs slow-client, provider outage, Redis/ClickHouse/Postgres degradation, backup restore, chaos, and rollback scenarios. Promotion is blocked when declared SLO, RPO, RTO, tenant, privacy, or cost limits fail.

### Evidence artifact inventory (4.E.1)

Each CI run publishes a manifest linking:

| Artifact | Purpose |
|---|---|
| `openapi-diff.json` | Contract regression gate |
| `playwright-report/` | Journey evidence (four roles × two tenants) |
| `axe-results.json` | Accessibility gate |
| `tenant-negative-junit.xml` | Cross-tenant isolation |
| `contract-fixtures/` | Old/new compatibility |
| `trace.zip` | Failure debugging (redacted) |

### Journey matrix (minimum)

1. Login → refresh → forced revocation → re-auth
2. Org switch → verify scope change on list APIs
3. Explore → filter → URL share → open trace → return preserves query
4. Trace Inspector: summary → matrix sort → Explain tree expand
5. Memory detail → lineage link → governed export preview
6. Incident create → timeline → evidence bundle download
7. Directive preview → approval → rollback pointer visible
8. Cost alert → hard-cap denial on proxy path
9. Operator SSE disconnect → reconnect with `Last-Event-ID` → no duplicate rows
10. Hostile prompt/HTML fixture → no script execution, sanitized render

### Branch protection inventory (4.E.1 / F4-034)

CI must verify GitHub branch protection includes every required job: Python tests, Semgrep, OpenAPI snapshot, Playwright, axe, tenant-negative, and supply-chain gates. A missing required check fails the inventory step — promotion blocked.

### Resilience scenarios (4.E.2)

| Scenario | Pass criteria |
|---|---|
| Slow client (1 B/s) | Bounded buffer, no memory leak, upstream closed safely |
| Provider mid-stream error | ADR-0027 verbatim close, same client behavior both providers |
| Postgres unavailable (policy) | Fail closed — no PassthroughRegistry allow-all |
| Restore drill | RPO met, tenant isolation post-restore |
| Rollback | Prior digest serves within RTO |
