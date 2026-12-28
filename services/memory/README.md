# Memory service

Python FastAPI service for tenant-scoped memory writes, semantic reads, hot-cache assembly,
feedback, vector persistence, PII/quarantine, deduplication, conflict/supersession, and
labels. Extraction workers remain in [`services/worker/`](../worker/). The milestone sections
below are historical evidence pointers; they are not a statement that the service is still a
Track B–C skeleton.

## Current HTTP surface

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/v1/memories` | Idempotent write pipeline; PII/quarantine, dedup, conflict, labels, persistence, and after-commit cache/index effects |
| POST | `/v1/memories/{memory_id}/forget` | Provisional GAP-007 revision-fenced tombstone; requires the caller's expected revision; not an accepted public lifecycle contract |
| POST | `/v1/memories/search` | Tenant/agent-scoped semantic search with HNSW and optional full-text fallback; unresolved conflicts are suppressed |
| GET | `/v1/memories/hot` | Tenant/agent hot-cache reads for context assembly; same conflict suppression |
| GET | `/v1/memories/{memory_id}/lineage` | Bounded, both-direction relationship traversal (`max_depth` 1–5, 100-edge cap) with the supersession tip |
| POST | `/v1/memories/{memory_id}/feedback` | Positive/negative/neutral feedback with scope validation |

All reads/writes require the appropriate permission and explicit `org_id`/agent scope. Active
rows only are returned; cross-tenant identifiers do not become existence oracles. Postgres/pgvector
is required for durable reads and for `X-Idempotency-Key` writes (durable ledger), the embedder for
vector writes, and Redis only for optional hot-cache behavior. Quarantine, conflict, deduplication, and cache failures use the
documented error envelopes rather than silently widening scope.

HTTP errors use the shared IBEX error envelope
(`{"error": {code, message, request_id, timestamp, detail?, docs_url?, field_errors?}}`), including
validation errors and unhandled failures. Every response echoes exactly one `X-Request-ID` header;
an inbound canonical UUID is accepted and echoed (lowercased), otherwise a UUID v4 is generated. The `/ready` probe
failure body keeps its documented `service_not_ready` shape and only gains the request id header.

All memory HTTP routes share a **256 KiB** whole-body cap (`IBEX_MEMORY_MAX_REQUEST_BODY_BYTES=262144`), enforced
before parsing by the shared ASGI `BodyLimitMiddleware`. Declared `Content-Length` over the cap is rejected without
reading; chunked bodies are counted and rejected at the same cap; accepted bodies are replayed unchanged and streaming
responses are untouched. Oversized requests return `413 PAYLOAD_TOO_LARGE` (`"Request body too large"`) with the standard
envelope and one `X-Request-ID`; `docs_url` uses `IBEX_MEMORY_DOCS_BASE_URL` (`{base}/errors/PAYLOAD_TOO_LARGE`) when
set. Invalid, negative, or conflicting `Content-Length` returns `400 VALIDATION_ERROR` (`"Invalid Content-Length
header"`). No request body or content is logged. The largest documented route (`POST /v1/memories`) has a derived
worst-case escaped size of ~152,508 bytes (1.72× headroom), and all six HTTP routes fit the cap.

For rolling-upgrade compatibility, every `409` response also carries a legacy top-level `detail`
mirror (`{"code", "message", ...extra}` without `request_id` or `timestamp`) derived from the
sanitized `error` payload, so extraction workers that predate the unified envelope can still read
`detail.code`. Roll out workers with the dual reader
(`services/worker/app/extraction/memory_writer.py`, which reads `error` then legacy `detail`)
before upgrading the memory service. Non-`409` responses never include the legacy mirror.

## Status

### m3.2.1 (Track B)

- Probes: `GET /health`, `GET /ready`, `GET /metrics`
- Composite scoring v2 + category half-life table (`app/scoring/`)
- `VectorStore` ABC + `InMemoryVectorStore` + `PgVectorStore` (`app/vectorstore/`)
  - Per-transaction `SET LOCAL app.current_org_id` + `SET LOCAL hnsw.ef_search`
  - Explicit `org_id` / `agent_id` filters on search; upsert updates embeddings on
    existing memory rows only (row create is Track C)
- Embedder HTTP client (`app/clients/embedding.py`) — `POST /v1/embed`, Bearer token,
  retries 429/502/503 + transport/timeout only; never logs texts/vectors/token
- Config: `IBEX_MEMORY_*`, `IBEX_HNSW_EF_SEARCH`, `IBEX_RANK_WEIGHT_*`, embedder URL/token
- ADR: [ADR-0053](../../engineering/adr/0053-vector-store-abstraction.md)
- Image: `ghcr.io/<repo>/memory` via `.github/workflows/docker-publish.yml`

### m3.C.1 (Track C — PII)

- Write-pipeline Stage seam: validate → pii → embed (`app/pipeline/`)
- Presidio two-tier detect/redact + quarantine (`app/pii/`, ADR-0054)
- Defaults: `IBEX_MEMORY_PII_REDACT_MIN_CONFIDENCE=0.70`, `IBEX_MEMORY_PII_SPACY_MODEL=en_core_web_md`
- Typed placeholders (`[EMAIL_ADDRESS]`, …); low-confidence findings → `status=quarantined`
- Benches: [`benchmarks/memory/pii/`](../../benchmarks/memory/pii/)

### m3.C.2 (Track C — Dedup)

- Stages: exact_dedup → embed → near_dedup (`app/dedup/`, ADR-0055)
- Exact: SHA-256 of normalized post-PII content; bump `retrieval_count` on hit; skip embed
- Near: `VectorStore.search` with `IBEX_MEMORY_NEAR_DUPLICATE_SIM_THRESHOLD` (default 0.92, strict `>`)
- Partial unique index: `000018_memories_content_hash_unique_active`
- Metric: `ibex_memory_dedup_total{result=exact_duplicate|near_duplicate|novel}`

### m3.C.3 (Track C — Temporal conflict)

- Stage: `conflict` after near_dedup (`app/conflict/`, ADR-0056)
- Interval-overlap-first: same subject + newer `valid_from` + non-overlapping →
  `supersedes` (zero LLM); overlap / missing `valid_from` → pluggable classifier
- Persist helpers: `apply_supersession`, `insert_relationship` (org-scoped)
- Metrics: `ibex_memory_conflicts_total{outcome}`, `ibex_memory_conflict_llm_calls_total`
- Toggle: `IBEX_MEMORY_CONFLICT_DETECTION_ENABLED` (default true)

### m3.C.4 (Track C — Multi-label classification)

- Optional `labels[]` on `POST /v1/memories` (1–5 labels, per-label confidence; ADR-0048)
- `app/write/labels.py` — `resolve_write_labels`, validation, backward-compat synthesis from scalar `category` + `confidence` when `labels` omitted
- Transactional `insert_labels_session` + `reload_memory_session` in orchestrator (same txn as memory insert); app never `UPDATE memories.category` — trigger `sync_memory_primary_category` only
- Empty explicit `labels: []` → `ValidationError`; duplicate label → `409`-class validation error
- Milestone: [3.C.4](../../engineering/roadmap-archive/legacy-roadmap/phase-3-memory-engine/milestones/3.c.4-multi-label-classification.mdx); tracking [#630](https://github.com/Rick1330/ibex-harness/issues/630)

### m3.D.1 (Track D — Semantic search read path)

- `POST /v1/memories/search` — embed query, HNSW vector search via `VectorStore`, GIN
  full-text fallback when `len(vector_hits) < limit` (toggle:
  `IBEX_MEMORY_SEARCH_FALLBACK_ENABLED`)
- `app/read/` — `MemoryReadRepository.find_similar`, `full_text_search`, merge + hydrate
- Auth: `memory:read`; org/agent scoped; active rows only (`status=active`, `deleted_at IS NULL`)
- Metric: `ibex_memory_search_fallback_total{triggered}`
- Tests: unit merge/boundary + integration cross-org/agent/status/fallback/HTTP + index
  gates: HNSW `pg_stat idx_scan` runtime (`test_hnsw_index_scan_at_runtime`) and GIN EXPLAIN
  on a test-only probe (`test_gin_index_used_at_runtime` in
  `tests/integration/test_find_similar_plans.py`)
- Milestone: [3.D.1](../../engineering/roadmap-archive/legacy-roadmap/phase-3-memory-engine/milestones/3.d.1-semantic-search-read-path.mdx)

### m3.C.5 (Track C — Write orchestration)

- `POST /v1/memories` — documented contract ([API_DOCUMENTATION.md](../../engineering/API_DOCUMENTATION.md))
- Pipeline steps 7–9: transactional insert + supersession + escalations (`app/write/`, ADR-0057)
- Unique-violation on active content hash → bump + `409 DUPLICATE_CONTENT`
- After-commit Redis cache (`{org_id}:memory:{memory_id}`, `{org_id}:hot_memories:{agent_id}`) + vector upsert
- `memory_conflict_escalations` table (migration `000019`)
- Migration `000020` — `memory_conflict_escalations.status` enum type (follow-up to `000019`; PR #649)
- Auth: gRPC `ValidateToken` (`IBEX_AUTH_GRPC_ADDR`); permission `memory:write`
- Idempotency: `X-Idempotency-Key` via the tenant-scoped PostgreSQL
  `ibex_core.idempotency_ledger` (`(org, agent, key)` scope; shared
  `ibex-idempotency` package / `request-idempotency-core.v1`). Replay returns the
  stored `2xx` response; a reused key with a different body returns
  `409 IDEMPOTENCY_CONFLICT`; an active claim returns `409 IDEMPOTENCY_IN_PROGRESS`
  with `Retry-After`. When a key is supplied and Postgres is unavailable the write
  fails closed with `503 IDEMPOTENCY_UNAVAILABLE`.
- Atomic keyed writes: the memory row, labels, supersession, escalations,
  lifecycle event and ledger finalization (`finalize_in_transaction` with
  `FinalizeSpec(..., prepare=erased_create_prepare(...))` for the
  lock-and-marker check) commit in one transaction, with
  no in-transaction or post-commit retry loop. A finalize or keyed commit failure
  rolls the write back, releases the claim best-effort and returns `503`
  `IDEMPOTENCY_UNAVAILABLE`; `after_commit` runs only after a successful commit.
  If the commit outcome is ambiguous but the transaction did persist, a retry is
  answered by replay from the stored ledger response. A finalized create whose
  memory was later forgotten stores the content-free erased marker and replays
  `409 IDEMPOTENCY_KEY_ERASED`. Erased-marker scrubbing of existing ledger rows
  still happens in the forget transaction; worker-owned erasure remains separate.
- Observability: Prometheus job `memory` (:8005), Grafana dashboard `memory.json`

## HNSW benches

Live under top-level [`benchmarks/memory/`](../../benchmarks/memory/) (publish-aligned),
not under this service tree. Published JSON:
`site/public/benchmarks/hnsw-benchmark-data.json` (separate from proxy `benchmark-data.json`).

```bash
# compose-test Postgres on :5433, migrated:
POSTGRES_TEST_DSN=postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable \
  make memory-bench-smoke   # 10K
POSTGRES_TEST_DSN=postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable \
  make memory-bench         # 10K / 100K (1M is CI-only — Memory Benchmarks profile full)
```

Site: `/benchmarks/memory`. CI: `.github/workflows/memory-benchmark.yml`.

## Local

From the **repository root**:

```bash
cd services/memory && uv sync --group dev
uv run --directory services/memory uvicorn app.main:app --host 127.0.0.1 --port 8005
make test-memory              # unit (skips integration)
# compose-test Postgres on :5433, migrated:
POSTGRES_TEST_DSN=postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable \
  make test-memory-integration
```

If you are already inside `services/memory/`, use `make -C ../.. test-memory` (and the
same for `test-memory-integration`).

See [ENVIRONMENT_VARIABLES.md](../../engineering/ENVIRONMENT_VARIABLES.md) §11.
