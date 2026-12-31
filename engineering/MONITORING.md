# IBEX Harness — Monitoring & Observability

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

## 1) Purpose

IBEX Harness is a distributed system with:

- a latency-critical proxy path,
- async background processing,
- strict tenant isolation requirements,
- and cost/billing correctness constraints.

This document defines the **complete observability strategy**:

- what we measure (metrics),
- what we log (structured logs),
- how we trace (distributed tracing),
- how we alert (SLO-driven alerts),
- and how we debug “why did my agent do that?” issues.

Observability is a feature. If it is missing, the system is not production-ready.

---

## 2) Core Principles

### O1 — Every production incident should be diagnosable from telemetry

For any incident (latency spike, error spike, memory regression, auth failures), we must answer:

- What broke?
- When did it start?
- Which orgs/agents are impacted?
- Is it a dependency issue (Redis/Postgres/ClickHouse/provider)?
- What changed recently?
- What is the mitigation?

### O2 — Cardinality is a budget

Metrics with high-cardinality labels can melt Prometheus.
We measure what’s useful without exploding label space.

### O3 — Link everything via trace_id

- Every request must have `trace_id` and `request_id`.
- Logs must include `trace_id`.
- Traces must propagate across service boundaries (HTTP/gRPC/queues).

### O4 — SLOs drive alerting, not “CPU is high”

Alert on symptoms that matter to users:

- proxy p99 overhead,
- context assembly p95 latency,
- error rate,
- memory retrieval hit rate,
- queue backlog,
- billing pipeline integrity.

### O5 — Privacy by default

Do not store raw memory content in logs.
Do not store raw prompts/responses in logs by default.
Debug views can show content only with:

- explicit user permission,
- redaction pipeline,
- and audit logging.

---

## 3) Observability Stack

### Metrics

- **Prometheus**: collection + alert evaluation
- **Grafana**: dashboards + alert routing (optional)
- **Exporters**:
  - app-native Prometheus metrics endpoints (`/metrics`)
  - node exporter / kube-state-metrics in Kubernetes
  - postgres exporter, redis exporter, clickhouse exporter

### Logs

- Structured JSON logs to stdout
- Aggregation via:
  - **Loki** (preferred) or ELK
- Queries via Grafana Explore

### Traces

- **OpenTelemetry SDKs** in all services
- Export to **Tempo** or **Jaeger**
- Sampling:
  - 100% for errors and slow requests
  - low % for normal traffic

### Error Tracking

- **Sentry** for app-level errors with grouping
- Link Sentry events to trace_id/request_id

---

## 4) Identifiers and Correlation

### Required IDs

- `request_id`: unique per inbound request (UUID)
- `trace_id`: distributed trace identifier (W3C TraceContext)
- `org_id`: tenant identifier (UUID)
- `agent_id`: agent identifier (UUID when relevant)
- `session_id`: session identifier (UUID v7 preferred)

### Propagation rules

- HTTP: use `traceparent` header (W3C) + `X-Request-ID`
- gRPC: OTel propagation via metadata
- Queues/Streams: include trace context in message payload:
  - `trace_id`, `span_id` (optional), `request_id`

**Never** use user email or memory content as an identifier.

---

## 5) Metric Naming Conventions

### Format

```text
ibex_<service>_<metric_name>_<unit>
```

Examples:

- `ibex_proxy_request_duration_seconds`
- `ibex_context_assembly_duration_seconds`
- `ibex_memory_search_duration_seconds`
- `ibex_auth_token_validation_total`
- `ibex_worker_queue_depth`

### Metric Types

- Counters: `_total`
- Gauges: `_current` or no suffix
- Histograms: `_duration_seconds`, `_size_bytes`

### Label rules (cardinality discipline)

Allowed low-cardinality labels:

- `service` (static per service)
- `operation` (bounded enum)
- `status` (`success|error|timeout|degraded`)
- `provider` (`openai|anthropic|...`)
- `http_method`, `route` (route template, not raw path)
- `error_code` (bounded enum)
- `tier` (`free|pro|enterprise`)

Forbidden high-cardinality labels (do NOT use in metrics):

- `org_id`
- `agent_id`
- `session_id`
- `memory_id`
- `user_id`
- `request_id`
- `trace_id`
- raw URL paths
- raw exception messages

**Rule:** tenant-level breakdown belongs in ClickHouse analytics, not Prometheus.

---

## 6) Golden Signals (Required per service)

Every service must publish these metrics:

### 6.1 Traffic

- requests per second
- request counts by status

### 6.2 Errors

- error rate by class (4xx vs 5xx)
- known error_code counts

### 6.3 Latency

- histogram (p50/p95/p99)
- breakdown of critical stages (where relevant)

### 6.4 Saturation

- CPU/memory (via Kubernetes metrics)
- DB pool usage
- queue depth (workers)
- connection counts (proxy)

---

## 7) Service-Specific Metrics (Spec)

### 7.1 Proxy Service (Go) — latency-critical

#### Core request metrics

- `ibex_proxy_requests_total{operation,status}`
- `ibex_proxy_request_duration_seconds_bucket{operation,status}`
- `ibex_proxy_active_connections_current`
- `ibex_proxy_inflight_requests_current`

#### Stage breakdown (histograms)

- `ibex_proxy_auth_duration_seconds_bucket{status}`
- `ibex_proxy_rate_limit_duration_seconds_bucket{status}`
- `ibex_proxy_context_fetch_duration_seconds_bucket{stage,status}`
  - stages: `directive|hot_memories|history|context_grpc`
- `ibex_proxy_upstream_duration_seconds_bucket{provider,status}`
- `ibex_proxy_stream_duration_seconds_bucket{provider,status}`
- `ibex_proxy_overhead_seconds{assembly}` (histogram) — the ratified SLO metric.
  Wall time since request start minus the upstream provider's completion time,
  clamped at zero, observed once per completed **non-streaming** request. The one
  `assembly` label partitions that population:
  - `assembly="disabled"` — directive-only path (assembly off, skipped, failed
    open, or nothing to inject). **This is the ratified SLO population**; every
    rule in `ibex-slo.yml` selects it explicitly.
  - `assembly="enabled"` — assembled context was injected, so the sample
    legitimately includes the Context Assemble RPC. That is a different workload
    with an unratified target and is excluded from every SLO expression; mixing
    it in would page on assembly being switched on and hide a real regression
    behind a workload the 20 ms objective never described.

  The sample is taken **after** the response pipeline ran and the body was
  serialized (`finishProxyOverheadObservation`, called after
  `responsePipeline.Run` and `processed.Bytes()`), so it includes stage and
  serialization work. The `proxy_overhead_ms` embedded in the response body is the
  **pre-pipeline diagnostic** value and is deliberately smaller. Buckets are
  `ProxyEnforcementBuckets` (`packages/metrics/buckets.go`), which resolves
  1/2.5/5/10/20 ms individually. The 20 ms bound is the Go literal `0.020`;
  Prometheus stores the rendered float, so the label the burn rules must select
  is `le="0.02"`. The two strings are not interchangeable — a selector quoting
  `0.020` matches no series at all.
- `ibex_proxy_nonstreaming_requests_total{assembly}` (counter) — eligible
  non-streaming requests, incremented in the same call as the histogram
  observation, so the two cannot diverge. It is the traffic term of the absence
  alert: without it, "no observations" and "nothing to observe" are
  indistinguishable.
- `ibex_proxy_context_assemble_seconds` (histogram, no labels) — Context Assemble
  RPC wall time as the proxy sees it, fail-open outcomes included. Target p95
  ≤50 ms, **not yet ratified**, so it has no alert.

#### Cache and fallback behavior

- `ibex_proxy_auth_cache_hits_total{tier}` — `tier=lru`
- `ibex_proxy_auth_cache_misses_total{tier}` — `tier=lru|bloom`
- `ibex_proxy_auth_cache_lru_size`
- `ibex_proxy_auth_cache_lru_evictions_total`
- `ibex_proxy_auth_cache_bloom_fp_total`
- `ibex_proxy_revocation_invalidate_total` — LRU invalidations from Redis pub/sub
- `ibex_proxy_fallbacks_total{reason}`
  - reasons (provider substitution, ADR-0077): `provider_circuit_open|provider_5xx|provider_timeout`
  - reserved / other features (not yet emitted by proxy): `context_timeout|redis_down|auth_down|memory_timeout`
- `ibex_proxy_circuit_breaker_state_current{provider,state}`
  - state: `closed|open|half_open`

#### Rate limiting

- `ibex_proxy_rate_limited_total{level}`
  - level: `agent|org|global|quota_monthly`
- `ibex_proxy_quota_exceeded_total{quota_type}`
  - quota_type: `monthly_tokens|memory_quota|requests_daily`

#### Streaming correctness

- `ibex_proxy_stream_client_disconnects_total`
- `ibex_proxy_stream_upstream_disconnects_total`
- `ibex_proxy_stream_backpressure_events_total`

### 7.2 Auth Service (Go)

- `ibex_auth_token_validations_total{result}`
  - result: `valid|invalid|expired|revoked|org_suspended`
- `ibex_auth_token_validation_duration_seconds_bucket{result}`
- `ibex_auth_jwt_issued_total{type}`
  - type: `access|refresh`
- `ibex_auth_jwt_verification_failures_total{reason}`
  - reason: `bad_signature|expired|aud_mismatch|iss_mismatch|unknown_kid`
- `ibex_auth_mfa_challenges_total{result}`
  - result: `verified|failed|expired`
- `ibex_auth_revocations_total{type}`
  - type: `pat|org_token|service_token`
- `ibex_auth_revocation_publish_total{result}` — Redis PUBLISH outcomes (`ok|error`) for token revocation pub/sub

### 7.3 Memory Service (Python)

**OpenTelemetry Tracing:**
- Inbound HTTP span: `memory.http` (continues inbound W3C `traceparent` context).
  It records the FastAPI route template in `http.route` after routing; raw request paths
  are never recorded (they carry memory UUIDs and would be high cardinality). Templates come
  from `APIRoute`; the built-in `/docs` and `/openapi.json` routes expose none, and a mounted
  FastAPI sub-app records its inner template without the mount prefix. When no template is
  available `http.route` is omitted rather than falling back to the raw path.
- Dependency spans:
  - `vector_search` (`db.system: "postgresql"`, `search.mode: "user_retrieval"`)
  - `full_text_search` (`db.system: "postgresql"`, `db.operation: "full_text_search"`)
  - `hydration` (`db.system: "postgresql"`, `db.operation: "hydrate"`, `memory.candidate_count`)
  - `rerank` (`server.address`, `rerank.endpoint_host`, `rerank.outcome: "applied" | "degraded"`)
  - `embedder.embed` (`server.address`, `embedder.batch_size`)
  - `redis.read_hot` (`db.system: "redis"`, `db.operation: "zrevrange"`)
- Security & Cardinality: Spans never record memory text, queries, or auth tokens.
  Exception events are never recorded (`record_exception=False`); an error status carries only
  the exception class name, never `str(exc)` or a stack trace. The SQLAlchemy engine is created
  with `hide_parameters=True` so a failed statement cannot render bound parameters.
- Sampling: root spans default to 1% (`OTEL_SAMPLE_RATIO`, ADR-0019 §4). `OTEL_TRACES_SAMPLER`
  is not consulted because the SDK sampler is configured explicitly.
- Exporter: OTLP/HTTP (`OTEL_EXPORTER_OTLP_ENDPOINT`); an empty endpoint keeps context
  propagation but exports no spans. The Go services use the shared `packages/telemetry` package;
  the Python services mirror ADR-0019 with their own OTLP/HTTP wiring. Consolidating
  `services/memory`, `services/mcp-operator`, and `services/worker` onto one Python telemetry
  package is tracked as a follow-up issue.

- `ibex_memory_write_total{status}`
- `ibex_memory_write_duration_seconds_bucket{status}`
- `ibex_memory_search_total{status}`
- `ibex_memory_search_duration_seconds_bucket{status}`
- `ibex_memory_dedup_total{result}`
  - result: `exact_duplicate|near_duplicate|novel`
- `ibex_memory_conflicts_total{outcome}`
  - outcome: `supersedes|contradicts|near_duplicate|unrelated|no_conflict|escalate_pending`
- `ibex_memory_conflict_llm_calls_total`
  - classifier invocations during conflict detection (m3.C.3 / ADR-0056)
- `ibex_memory_quarantined_total{reason}`
  - reason: `pii|injection_risk`
- `ibex_memory_cache_hits_total`
- `ibex_memory_cache_misses_total`
- `ibex_memory_vector_query_candidates_current` (gauge / summary)
- `ibex_memory_pgvector_index_lag_seconds` (if async indexing lag tracked)

### 7.4 Context Assembly (Python gRPC)

- `ibex_context_assembly_total{status}`
- `ibex_context_assembly_duration_seconds_bucket{status}`
- `ibex_context_deadline_exceeded_total`
- `ibex_context_budget_utilization_ratio` (histogram)
- `ibex_context_memories_included_count` (histogram)
- `ibex_context_candidates_evaluated_count` (histogram)
- `ibex_context_compression_invocations_total`
- `ibex_context_retrieval_failures_total{stage}`
  - stage: `directive|hot|cold|history`

### 7.5 Embedder (Python)

- `ibex_embed_requests_total{status}`
- `ibex_embed_duration_seconds_bucket{status}`
- `ibex_embed_batch_size` (histogram)
- `ibex_embed_batch_flush_reason_total{reason}`
  - reason: `size_threshold|time_threshold`
- `ibex_embed_model_load_failures_total`
- `ibex_embed_input_truncated_total` (if truncation exists)

### 7.6 Workers (Celery)

**Shipped m3.5.A.2:** per-task OTel spans (`ibex-worker` tracer), Prometheus `/metrics` on `IBEX_WORKER_METRICS_PORT` (default **8006**), dead-letter counter, and Postgres `ibex_core.failed_tasks` persistence.

- `ibex_process_up` — worker process metrics server healthy
- `ibex_worker_task_dead_letter_total{task_name}` — increments once per exhausted-retry failure (not per intermediate retry)
- `ibex_worker_usage_export_outcome_total{outcome}` — one increment per settled usage-export outbox row outcome (`delivered`, `failed`, `poisoned`, `skipped`) or pruned terminal poison row (`pruned_poison`); failures and poison counts also emit sanitized warning logs and a `degraded` task status. Rejected ClickHouse credentials (`401`/`403`) abort with a sanitized `usage_export_delivery_auth_rejected` warning and degraded status without poisoning the row.
- `ibex_worker_enqueue_dispatch_outcome_total{outcome}` — one increment per bounded batch claim and per settled worker-enqueue outbox row outcome (`claimed`, `dispatched`, `failed`, `poisoned`, `skipped`) or pruned terminal poison row (`pruned_poison`); failures and poison counts also emit sanitized count-only warning logs and a `degraded` task status. No payload, task id, dedupe key, or turn content is logged or returned.
- `ibex_worker_capture_archive_without_memory_id_total` — increments when a capture archive is written for an event whose payload carries no usable memory id. Such an event has no `ibex_core.memory_artifact_refs` row, so a later memory forget cannot reach its archived copy; a non-zero rate is a provenance coverage hole, not a task failure.
- `ibex_worker_memory_erasure_total{state}` — one increment per settled `memory_lifecycle_outbox` row: `complete`, `partial`, or `failed` (terminal, after `erasure_deadline` passed with a store unproven). A sustained `partial` rate means a store is not answering; `failed` means a memory's external copies are still there and need an operator. Because the metric is a monotonic counter, `ibex-worker.yml` alerts on `increase(ibex_worker_memory_erasure_total{state="failed"}[1h]) > 0` (`IBEXWorkerMemoryErasureFailed`) — a **new-failure notification** that returns to zero when no new terminal failure occurs inside the window. It is deliberately not an unresolved-state gauge: a repaired-and-replayed erasure clears the alert as the window passes, while the durable record stays in `ibex_core.memory_lifecycle_outbox WHERE erasure_state = 'failed'` and `ibex_core.erasure_store_receipts` for the operator to inspect.
- `ibex_worker_memory_erasure_store_total{store,status}` — one increment per store per erasure run: `store` is `objectstore|session_event` for the stores the consumer can prove, plus `clickhouse` when a ref names one; `status` is `verified|failed|not_applicable`. `failed` is never counted as `verified`, and `not_applicable` is only counted for a store whose producer records a ref for every copy (object store, session event) — ClickHouse has no such producer, so it is never counted `not_applicable`.
- `ibex_worker_tasks_total{task_name,status}` (planned)
- `ibex_worker_task_duration_seconds_bucket{task_name,status}` (planned)
- `ibex_worker_retries_total{task_name}` (planned)
- `ibex_worker_queue_depth_current{queue_name}` (planned)
- `ibex_worker_idempotency_replays_total{task_name}` (planned)

**Prometheus scrape (local):** job `worker` → `host.docker.internal:8006` (`infra/monitoring/prometheus/prometheus.yml`).

**Alert:** `IBEXWorkerTaskDeadLettered` — `rate(ibex_worker_task_dead_letter_total[5m]) > 0` for 1m (`infra/monitoring/prometheus/rules/ibex-worker.yml`).

### 7.7 API Server (Python management plane)

- `ibex_api_requests_total{route,status}`
- `ibex_api_request_duration_seconds_bucket{route,status}`
- `ibex_api_db_query_duration_seconds_bucket{query_type}`
- `ibex_api_db_pool_in_use_current`
- `ibex_api_cache_hit_total{cache}`
- `ibex_api_cache_miss_total{cache}`

### 7.8 Console (Nuxt 4 + Nitro)

Client metrics are optional, but recommended via RUM:

- `ibex_console_page_load_seconds` (p50/p95)
- `ibex_console_api_error_total{code}`
- `ibex_console_js_error_total`

---

## 8) Logging Specification (Structured JSON)

### Required fields

All logs must include:

- `timestamp` (ISO8601)
- `level` (`DEBUG|INFO|WARN|ERROR`)
- `service`
- `message`
- `trace_id` (if in request context)
- `request_id` (if in request context)

When available, include:

- `org_id`, `agent_id`, `session_id` (IDs only)
- `operation`
- `duration_ms`
- `status`
- `error_code` (bounded enum)

### Forbidden fields

Never log:

- token values / API keys / secrets
- raw memory content by default
- full prompts or completions by default
- passwords, MFA codes, JWT payloads

### PII and content logging policy

If you need to log content for debugging:

- require explicit `IBEX_LOG_SENSITIVE=true` AND `IBEX_ENV=development`
- redact known PII patterns
- truncate content to a safe max length
- add audit log entry when sensitive logging enabled (staging/prod)

### Example log lines

Proxy request success:

```json
{
  "timestamp": "2026-05-30T12:00:01.123Z",
  "level": "INFO",
  "service": "proxy",
  "message": "proxied inference request",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "request_id": "a1b2c3d4-e5f6-...",
  "org_id": "123e4567-e89b-...",
  "agent_id": "550e8400-e29b-...",
  "session_id": "7c9e6679-7425-...",
  "provider": "openai",
  "model": "gpt-4-turbo",
  "memories_injected": 5,
  "context_assembly_ms": 42,
  "proxy_overhead_ms": 16,
  "status": "success"
}
```

Auth failure (no token):

```json
{
  "timestamp": "2026-05-30T12:00:02.456Z",
  "level": "WARN",
  "service": "proxy",
  "message": "authentication failed",
  "trace_id": "....",
  "request_id": "....",
  "status": "auth_failed",
  "error_code": "MISSING_TOKEN"
}
```

Redis degraded fallback:

```json
{
  "timestamp": "2026-05-30T12:00:03.000Z",
  "level": "WARN",
  "service": "proxy",
  "message": "redis unavailable; using local conservative rate limiter",
  "trace_id": "....",
  "request_id": "....",
  "status": "degraded",
  "fallback_reason": "redis_down"
}
```

---

## 9) Tracing Specification (OpenTelemetry)

### 9.1 Span naming

Use consistent names:

- `proxy.request`
- `proxy.auth.validate`
- `proxy.ratelimit.check`
- `proxy.context.directive`
- `proxy.context.hot_memories`
- `proxy.context.history`
- `proxy.context.grpc`
- `proxy.upstream.call`
- `proxy.stream.forward`
- `context.assemble`
- `memory.search`
- `memory.write`
- `memory.http`
- `vector_search`
- `full_text_search`
- `hydration`
- `rerank`
- `embedder.embed`
- `redis.read_hot`
- `auth.validate_token`

Python services name their server span `<service>.http` (for example `memory.http`); the
`{method} {route_template}` naming in ADR-0019 §5 applies to the Go services.

### 9.2 Span attributes (low cardinality)

Allowed attributes:

- `service.name`
- `http.request.method`, `http.route`, `http.response.status_code` (current OTel semconv)
- `rpc.service`, `rpc.method`
- `provider`, `model`
- `status` (`success|error|timeout|degraded`)
- `error_code` (bounded enum)
- database spans: `db.system`, `db.operation`, `search.mode`
- rerank spans: `server.address`, `rerank.endpoint_host`, `rerank.outcome`
- embedder spans: `embedder.batch_size`
- memory hydration: `memory.candidate_count`

Never record raw request paths (`url.path`) as a span attribute; use `http.route` (the
route template) instead. Raw paths carry identifiers and are high cardinality.

`http.request.method` is bounded to the registered HTTP method set; any other
caller-supplied method token becomes `_OTHER` before it reaches a span or a metric label.

Avoid attributes:

- org_id, agent_id, session_id in span attributes (high cardinality)

Instead:

- log them in structured logs
- store tenant breakdown in ClickHouse analytics

### 9.3 Sampling

Default: 1% normal requests (`OTEL_SAMPLE_RATIO=0.01`, ADR-0019 §4).

Python services mirror ADR-0019 with the OTLP/HTTP exporter; an invalid or out-of-range
`OTEL_SAMPLE_RATIO` falls back to the 1% default rather than clamping. `OTEL_TRACES_SAMPLER` is
not consulted because the SDK sampler is configured explicitly.

Exception detail is never exported: spans are created with `record_exception=False` and
`set_status_on_exception=False`, and an error status carries only the exception class name.

Head-based sampling cannot honour the "always sample errors" rule below on its own: a
non-sampled parent drops the whole trace before the error is known. Error-priority export
requires tail sampling at the collector (ADR-0019 §4).

Always sample:

- errors
- requests above “slow” threshold:
  - proxy total > 500ms
  - context assembly > 100ms
  - memory search > 200ms

Implementation approach:

- tail-based sampling in Tempo/Collector if available, OR
- head-based sampling in SDK + “force sample on error” logic where possible.

### 9.4 Async boundaries

When publishing a job to a queue/stream:

- include `traceparent` and `tracestate` in message metadata
- worker extracts and continues trace

---

## 10) Dashboards (Grafana)

### 10.1 Dashboard: “System Overview”

Panels:

- RPS by service
- Error rate by service (5xx and 4xx separately)
- p95/p99 latency for proxy and context
- Redis health (latency, errors)
- Postgres health (connections, slow queries)
- Queue depth (workers)
- Provider availability (circuit breaker open counts)
- SLO burn rate (see SLO section)

### 10.2 Dashboard: “Proxy — Critical Path”

> **Pull-forward (Phase 2.5 exit / ADR-0051):** Local Docker Compose LGTM stack ships under
> `infra/compose/observability/` with provisioned Grafana dashboards (including Proxy Critical Path).
> Use `make observability-up` / `make observability-smoke`. Org-wide HA Prometheus/Grafana/Loki/Tempo
> multi-cluster hardening remains deferred beyond Phase 5; Phase 5 itself is Advanced Retrieval,
> not the observability platform.

Panels:

- proxy overhead p50/p95/p99
- auth validation latency p95
- rate limit check latency p95
- context assembly latency p95
- upstream provider latency p95/p99
- fallbacks by reason
- circuit breaker state counts
- active connections / inflight requests
- stream disconnect events

### 10.3 Dashboard: “Memory System”

Panels:

- memory write rate + latency
- memory search rate + latency
- dedup outcomes (exact/near/novel)
- quarantined memories rate
- conflict resolutions rate by type
- cache hit rate
- pgvector query candidates (distribution)

### 10.4 Dashboard: “Workers”

Panels:

- tasks processed/sec by task_name
- retry rate by task_name
- DLQ depth by task_name
- queue depth by queue_name
- task duration p95 by task_name

### 10.5 Dashboard: “Billing Integrity”

Panels:

- billing events ingestion rate
- billing pipeline lag (event time vs processed time)
- reconciliation errors count
- usage counters vs billing events delta

---

## 11) Alerts (Prometheus Rules)

### 11.1 Alert severity

- **P1**: page immediately (user impact / security / data loss risk)
- **P2**: urgent, page if persistent
- **P3**: ticket + investigate in business hours

### 11.2 P1 Alerts (examples)

**Proxy is down or rejecting traffic**

- Condition: `up{job="proxy"} == 0` for 1m
- Condition: `rate(ibex_proxy_requests_total{status="error"}[5m]) / rate(ibex_proxy_requests_total[5m]) > 0.10` for 5m

**Tenant isolation suspicion**

- Condition: any log/metric event `tenant_isolation_violation_total > 0`
- This should be “never happens”; immediate incident.

**Auth failures spike**

- Condition: `rate(ibex_auth_token_validations_total{result="invalid"}[5m])` sudden jump AND overall traffic stable
- Often indicates token leak/attack or breaking client update.

**Billing pipeline broken**

- Condition: billing ingest rate drops to near zero while proxy traffic exists
- Condition: billing pipeline lag > threshold for sustained time

### 11.3 P2 Alerts (examples)

> Severity vocabulary: the shipped SLO rules label severity `page`/`ticket`
> (checked by `check-alert-routing.py`); the hand-written examples below still use
> the older P1/P2/P3 vocabulary. Where the two disagree, the rule file wins.

**Proxy overhead SLO burn (shipped — `infra/monitoring/prometheus/rules/ibex-slo.yml`)**

- `IbexProxyOverheadFastBurn` (`page`): `ibex:sli_proxy_overhead:burn_rate_1h > 14.4`
  **and** `ibex:sli_proxy_overhead:burn_rate_5m > 14.4` for 2m — about 2% of the
  30-day error budget spent per hour.
- `IbexProxyOverheadSlowBurn` (`ticket`): `ibex:sli_proxy_overhead:burn_rate_6h > 6`
  **and** `ibex:sli_proxy_overhead:burn_rate_30m > 6` for 15m — about 5% of the
  budget per six hours with no single bad window.
- `IbexProxyOverheadSLIAbsent` (`ticket`): the SLI is unmeasurable while
  `ibex_proxy_nonstreaming_requests_total{assembly="disabled"}` advances — either
  `absent(ibex_proxy_overhead_seconds_count{assembly="disabled"})` or that series
  present but **not advancing**, for 15m. `absent()` alone sees only the first
  case: with `_count` present, every bad-share ratio computes 0/0 and both burn
  alerts stay quietly healthy. The traffic guard keeps an idle stack from raising
  a ticket; a stopped proxy is `IbexProxyDown`.
- Every expression above pins `assembly="disabled"` — the ratified population.
  `assembly="enabled"` requests ran the Context Assemble RPC and are deliberately
  excluded.
- Burn rate is the share of requests over the 20 ms boundary divided by the 1%
  budget of a 99% objective; the bad share is read from the `le="0.02"` bucket
  (the rendered form of the `0.020` Go literal in `buckets.go`), not from
  `histogram_quantile`. `infra/scripts/slo-rules-check.sh` renders the family's
  bounds through the Prometheus client and rejects any selector that is not a
  label in that set, so quoting the literal fails the gate instead of silently
  producing an empty vector.
- Recording rules behind them: `ibex:proxy_overhead_seconds:p99_5m`,
  `ibex:proxy_overhead_seconds:p99_1h`, and `ibex:sli_proxy_overhead:bad_ratio_*` /
  `ibex:sli_proxy_overhead:burn_rate_*` on 5m/30m/1h/6h.

**Context assembly p95 too slow** (illustrative only — no rule ships; the metric is
`ibex_proxy_context_assemble_seconds` and the p95 ≤50 ms target is unratified)

- Condition: `histogram_quantile(0.95, rate(ibex_proxy_context_assemble_seconds_bucket[5m])) > 0.05` for 10m

**Redis degraded**

- Condition: `rate(ibex_proxy_fallbacks_total{reason="redis_down"}[5m]) > 0` for 5m
- Condition: redis exporter shows high latency or frequent reconnects

**Worker backlog**

- Condition: `ibex_worker_queue_depth_current{queue_name="memory_extraction"} > 10000` for 10m

### 11.4 Example Prometheus rule snippets

```yaml
groups:
  - name: ibex-proxy
    rules:
      - alert: IbexProxyDown
        expr: up{job="proxy"} == 0
        for: 1m
        labels:
          severity: P1
        annotations:
          summary: "Proxy is down"
          description: "No proxy instances are up for >1m."

      # Shipped fast-burn rule, abbreviated. The rule file is authoritative and
      # also carries the slow burn, the SLI-absent ticket and the recording rules.
      - alert: IbexProxyOverheadFastBurn
        expr: |
          ibex:sli_proxy_overhead:burn_rate_1h > 14.4
          and
          ibex:sli_proxy_overhead:burn_rate_5m > 14.4
        for: 2m
        labels:
          severity: page
        annotations:
          summary: "Proxy overhead burn rate is 14.4x the 99% / 20 ms error budget"
          description: ">14.4% of requests over the 20 ms budget for 1h and 5m."

  - name: ibex-context
    rules:
      # Illustrative only: no context-assembly rule ships. The metric is
      # ibex_proxy_context_assemble_seconds and the p95 <= 50 ms target is
      # unratified (05-request-lifecycle-and-slos.md), so it gets a rule when the
      # number is ratified, not before.
      - alert: IbexContextAssemblySlow
        expr: |
          histogram_quantile(0.95,
            rate(ibex_proxy_context_assemble_seconds_bucket[5m])
          ) > 0.05
        for: 10m
        labels:
          severity: P2
        annotations:
          summary: "Context assembly p95 too slow"
          description: "p95 context assembly > 50ms for 10m."

  - name: ibex-workers
    rules:
      - alert: IbexWorkerBacklogMemoryExtraction
        expr: ibex_worker_queue_depth_current{queue_name="memory_extraction"} > 10000
        for: 10m
        labels:
          severity: P2
        annotations:
          summary: "Memory extraction backlog growing"
          description: "Queue depth > 10k for 10m."
```

---

## 12) SLOs / SLIs (What We Guarantee)

### 12.1 Proxy Availability SLO

- SLI: successful proxy requests / total proxy requests
- SLO: 99.9% monthly

### 12.2 Proxy Overhead Latency SLO

**Ratified objective: p99 ≤ 20 ms** of proxy enforcement overhead, sourced from
[`architecture-v2/05-request-lifecycle-and-slos.md`](architecture-v2/05-request-lifecycle-and-slos.md)
§Timing policy. That document is the only place the number is allowed to change;
every other file, rule and dashboard reads it from there.

- SLI: `ibex_proxy_overhead_seconds{assembly="disabled"}` (histogram, seconds) —
  p99 via `histogram_quantile` over the aggregated bucket set, recorded as
  `ibex:proxy_overhead_seconds:p99_5m` and `ibex:proxy_overhead_seconds:p99_1h`.
- Population: `assembly="disabled"` is the ratified population (no Context
  Assemble RPC ran). `assembly="enabled"` requests paid the Assemble RPC and are a
  different workload with an unratified target, excluded from every SLO
  expression. `ibex_proxy_nonstreaming_requests_total{assembly}` is the matching
  traffic counter, incremented in the same call as the observation.
- Sample boundary: the observation is taken after `responsePipeline.Run` and body
  serialization. It keeps full duration precision; the provider leg is subtracted
  at whole-ms resolution, so the sample can overstate by less than 1 ms and never
  understates — the safe direction for a ceiling objective.
- Objective: p99 ≤ 20 ms, i.e. a 99% objective whose error budget is the 1% of
  requests allowed over the 20 ms boundary.
- Profile: excludes provider time and post-header stream time. The ratified
  profile is the warm mock-provider local/protected run with a warm
  auth/rate-limit/directive cache and context assembly disabled. It is not a
  hosted/reference performance claim.
- **Coverage limit:** the histogram is observed once per completed
  **non-streaming** request, so a p99 that holds here says nothing about
  streaming responses. A streaming-only regression would not move this SLI.
- Alerting: `IbexProxyOverheadFastBurn` (`page`), `IbexProxyOverheadSlowBurn`
  (`ticket`) and `IbexProxyOverheadSLIAbsent` (`ticket`) in
  `infra/monitoring/prometheus/rules/ibex-slo.yml`. See §11.3.
- Evidence state: the blocking PR-time Go benchmark gate is a relative
  warm-path comparison, not p99 evidence; no recent passing full-chat p99 run is
  published, so the objective remains an owned target rather than a measured
  production SLO.

### 12.3 Memory Search Latency SLO

- SLI: memory search p95
- SLO: p95 < 100ms (for typical dataset sizes)

### 12.4 Auth Validation SLO

- SLI: auth validation p95 (cache hit path)
- SLO: p95 < 2ms for cache hits; p95 < 20ms for cache misses

### 12.5 Billing Integrity SLO

- SLI: % of proxy requests that produce a billing event within 5 minutes
- SLO: 99.99%

### 12.6 Error Budget Policy

If an SLO error budget burn exceeds thresholds:

- freeze feature deploys
- prioritize reliability fixes
- escalate to “stability sprint”

---

## 13) Runbooks (Minimum Required)

Every P1/P2 alert must have a runbook link.
Operational runbooks: [runbooks/RUNBOOKS.md](runbooks/RUNBOOKS.md) (index: [runbooks/README.md](runbooks/README.md)).

Minimum runbooks:

- Proxy down
- Redis down / degraded
- Postgres failover
- ClickHouse down (buffering behavior)
- Auth validation failures spike
- Worker backlog
- Provider circuit breakers opening
- Suspected tenant isolation violation (P1)

Runbook template:

```markdown
# Runbook: <Alert Name>

## Symptoms
- ...

## Likely Causes
- ...

## Immediate Actions (first 15 minutes)
1. ...
2. ...

## Diagnosis
- commands / queries
- dashboards to check
- logs to filter

## Mitigation
- steps to reduce impact

## Recovery
- how to restore normal

## Follow-ups
- what to fix permanently
```

---

## 14) “Why did my agent do that?” Debugging View (Observability Requirement)

A key product promise is explainability:

For any inference trace, we must be able to show:

- directive version used
- memories retrieved and injected
- ranking scores (at least composite + components)
- token budget breakdown
- tool calls detected
- outcome/feedback signals if present

Required data sources:

- ClickHouse inference_traces: timings, token counts, memory_ids
- ClickHouse memory_access_log: per-memory scores and ranks
- Postgres directive_versions: content hash/version id
- Postgres sessions/checkpoints/events: timeline reconstruction

This view must be accessible in the dashboard and must not require log scraping.

---

## 15) Verification Checklist (Local Phase 2.5 LGTM — not production HA)

Phase 2.5.G7 / ADR-0051 signs off **local Compose** evidence (Grafana on loopback, Prometheus scrape of
host services, Alertmanager rules loaded, optional OTLP→Tempo). Org-wide SLO burn alerts are no longer
uniformly later-phase work: the proxy-overhead objective (p99 ≤20 ms) now ships recording rules, a fast/slow
multi-window burn pair and an SLI-absent ticket in `infra/monitoring/prometheus/rules/ibex-slo.yml`, gated by
`make slo-rules-check`. Context assembly (p95 ≤50 ms / p99 ≤100 ms) and memory retrieval remain **targets
pending ratification and measurement**, not alerting SLOs. Production HA collectors and full runbook coverage
remain later-phase work.

Before Phase 2.5 exit is considered verified locally:

- [x] `/metrics` endpoint exists and is scraped (local: `make observability-up`)
- [x] request rate, error rate, latency metrics exist (proxy/auth; embedder/mcp golden signals in Phase 2.5.G7)
- [x] logs are structured JSON and include trace_id/request_id (Go services via `packages/logger`)
- [x] OTel traces propagate across boundaries when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (proxy/auth → collector → Tempo)
- [x] at least one Grafana dashboard exists for the service (IBEX folder: Overview / Proxy Critical Path / Auth / Embedder+MCP)
- [x] alerts exist for the service’s key failure modes (local Alertmanager rules in `infra/monitoring/prometheus/rules/`)
- [ ] runbooks exist for P1/P2 alerts (partial — see `runbooks/`; expand with Phase 3+)
- [x] no high-cardinality metric labels are used (ADR-0021 forbidden org/agent/user/session labels)

---

This observability spec is part of correctness.
If it isn’t measurable, it isn’t operable.
