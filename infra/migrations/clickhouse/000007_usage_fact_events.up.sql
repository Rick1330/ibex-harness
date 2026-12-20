-- ADR-0101: durable worker usage-export projection and exact query-time dedupe.
--
-- Legacy ibex.usage_facts and the proxy producer are intentionally untouched.
-- Every legacy row is preserved unchanged in the effective view (including
-- repeated client-supplied request_id values), so legacy summing/counting
-- semantics are unchanged. Worker events are stored separately with a stable
-- (org_id, event_id) identity in a ReplacingMergeTree. The effective view
-- deduplicates only worker events with deterministic ranked LIMIT 1 BY
-- (org_id, event_id) over FINAL, never relying on background merges alone.
--
-- No TTL: financial retention matches usage_facts. The configured 13-month
-- retention partition sweep drops both tables' expired month partitions.
-- Requires x-multi-statement=true on the migrate DSN.

CREATE TABLE IF NOT EXISTS ibex.usage_fact_events
(
    event_id              UUID,
    request_id            String,
    org_id                UUID,
    agent_id              UUID,
    provider              LowCardinality(String),
    model                 LowCardinality(String),
    original_model        Nullable(String),
    fallback_model        Nullable(String),
    fallback_reason       LowCardinality(String) DEFAULT '',

    input_tokens          UInt32,
    output_tokens         UInt32,
    total_tokens          UInt32,

    estimated_cost_cents  Int64,
    actual_cost_cents     Nullable(Int64),
    rate_card_version     String,
    completeness          LowCardinality(String) DEFAULT 'partial',

    occurred_at           DateTime64(3, 'UTC'),
    received_at           DateTime64(3, 'UTC') DEFAULT now64(3),
    event_date            Date MATERIALIZED toDate(occurred_at)
)
ENGINE = ReplacingMergeTree(received_at)
PARTITION BY toYYYYMM(event_date)
ORDER BY (org_id, event_id, request_id)
SETTINGS index_granularity = 8192;

CREATE VIEW IF NOT EXISTS ibex.usage_facts_effective AS
SELECT
    request_id,
    org_id,
    agent_id,
    provider,
    model,
    original_model,
    fallback_model,
    fallback_reason,
    input_tokens,
    output_tokens,
    total_tokens,
    estimated_cost_cents,
    actual_cost_cents,
    rate_card_version,
    completeness,
    occurred_at
FROM ibex.usage_facts
UNION ALL
SELECT
    request_id,
    org_id,
    agent_id,
    provider,
    model,
    original_model,
    fallback_model,
    fallback_reason,
    input_tokens,
    output_tokens,
    total_tokens,
    estimated_cost_cents,
    actual_cost_cents,
    rate_card_version,
    completeness,
    occurred_at
FROM
(
    SELECT
        request_id,
        org_id,
        agent_id,
        provider,
        model,
        original_model,
        fallback_model,
        fallback_reason,
        input_tokens,
        output_tokens,
        total_tokens,
        estimated_cost_cents,
        actual_cost_cents,
        rate_card_version,
        completeness,
        occurred_at,
        event_id,
        received_at
    FROM ibex.usage_fact_events FINAL
    ORDER BY
        org_id ASC,
        event_id ASC,
        received_at DESC,
        occurred_at DESC,
        request_id ASC,
        provider ASC,
        model ASC,
        ifNull(original_model, '') ASC,
        ifNull(fallback_model, '') ASC,
        fallback_reason ASC,
        agent_id ASC,
        input_tokens ASC,
        output_tokens ASC,
        total_tokens ASC,
        estimated_cost_cents ASC,
        ifNull(actual_cost_cents, -1) ASC,
        rate_card_version ASC,
        completeness ASC
    LIMIT 1 BY
        org_id,
        event_id
);
