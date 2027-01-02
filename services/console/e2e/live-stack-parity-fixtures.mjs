/**
 * Test-only operator fixture builders for parity live-stack coverage.
 *
 * These mirror the served contract shapes for directives, evidence summary/deletions
 * and the session-filtered memories page. They are imported by live-stack.mjs and
 * used only by the local Playwright fixture server.
 */
const OBSERVED_AT = "2026-09-26T17:00:00Z"

function directiveSummaryFixture(org) {
  return {
    id: org.directiveId,
    agent_id: org.agentId,
    agent_name: org.agentName,
    agent_slug: org.agentSlug,
    is_active: true,
    injection_mode: "system_first",
    active_version_num: 2,
    version_count: 2,
    last_version_at: OBSERVED_AT,
    updated_at: OBSERVED_AT,
  }
}

export function directivePageFixture(org) {
  return {
    data: [directiveSummaryFixture(org)],
    pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
    observed_at: OBSERVED_AT,
  }
}

/** Second directive id used by the grouped Directives navigation toggle. */
export const GROUPED_DIRECTIVE_INACTIVE_ID = "66666666-6666-4666-8666-666666666667"

/** Third grouped directive: a second active row so the edge is not the first row. */
export const GROUPED_DIRECTIVE_SECOND_ACTIVE_ID = "66666666-6666-4666-8666-666666666668"

/**
 * Three directives, two active and one inactive, so grouping by state renders
 * two nonempty groups for cross-group keyboard navigation, and the active group
 * has a last row that is not the first row overall (Escape-then-j from it).
 */
export function groupedDirectivePageFixture(org) {
  return {
    data: [
      directiveSummaryFixture(org),
      {
        ...directiveSummaryFixture(org),
        id: GROUPED_DIRECTIVE_SECOND_ACTIVE_ID,
        is_active: true,
        updated_at: "2026-09-26T16:30:00Z",
      },
      {
        ...directiveSummaryFixture(org),
        id: GROUPED_DIRECTIVE_INACTIVE_ID,
        agent_id: "33333333-3333-4333-8333-333333333334",
        agent_name: "Triage Agent",
        agent_slug: "triage-agent",
        is_active: false,
        injection_mode: "system_append",
        active_version_num: null,
        version_count: 1,
        updated_at: "2026-09-26T16:00:00Z",
      },
    ],
    pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 3 },
    observed_at: OBSERVED_AT,
  }
}

export function groupedDirectiveDetailFixture(org, rawRange, id = GROUPED_DIRECTIVE_INACTIVE_ID) {
  return { ...directiveDetailFixture(org, rawRange), id }
}

const DIRECTIVE_RANGE_MS = {
  "24h": 24 * 60 * 60 * 1000,
  "7d": 7 * 24 * 60 * 60 * 1000,
  "30d": 30 * 24 * 60 * 60 * 1000,
}

export function directiveDetailFixture(org, rawRange) {
  const usageRange = rawRange === "24h" || rawRange === "30d" ? rawRange : "7d"
  const observedMs = Date.parse(OBSERVED_AT)
  const windowStart = new Date(observedMs - DIRECTIVE_RANGE_MS[usageRange]).toISOString()
  const twoHoursAgo = new Date(observedMs - 2 * 60 * 60 * 1000).toISOString()
  return {
    id: org.directiveId,
    agent_id: org.agentId,
    agent_name: org.agentName,
    agent_slug: org.agentSlug,
    is_active: true,
    injection_mode: "system_first",
    active_version_num: 2,
    version_count: 2,
    last_version_at: OBSERVED_AT,
    updated_at: OBSERVED_AT,
    versions: [
      {
        version_num: 2,
        content_digest: "sha256:9f2c4a1f0b3d",
        content_bytes: 2048,
        created_by: null,
        created_at: OBSERVED_AT,
        is_live: true,
      },
      {
        version_num: 1,
        content_digest: "sha256:4e8a1b7c9d20",
        content_bytes: 1024,
        created_by: null,
        created_at: "2026-09-24T12:00:00Z",
        is_live: false,
      },
    ],
    versions_truncated: false,
    usage: [
      { version_num: 2, sessions: 120, last_session_at: OBSERVED_AT },
      { version_num: 1, sessions: 40, last_session_at: twoHoursAgo },
    ],
    usage_truncated: false,
    usage_total_sessions: 160,
    usage_range: usageRange,
    usage_window_start: windowStart,
    observed_at: OBSERVED_AT,
    active_version_missing: false,
  }
}

const EVIDENCE_RANGE_MS = {
  "24h": 24 * 60 * 60 * 1000,
  "7d": 7 * 24 * 60 * 60 * 1000,
  "30d": 30 * 24 * 60 * 60 * 1000,
}

export function evidenceFixtures(org, rawRange) {
  const range = rawRange === "7d" || rawRange === "30d" ? rawRange : "24h"
  const observedMs = Date.parse(OBSERVED_AT)
  const windowStart = new Date(observedMs - EVIDENCE_RANGE_MS[range]).toISOString()
  const summary = {
    schema_version: "operator.evidence.summary.v1",
    range,
    window_start: windowStart,
    window_end: OBSERVED_AT,
    observed_at: OBSERVED_AT,
    runs_total: 1184,
    capture_complete_runs: 1089,
    completeness: {
      complete: 1089,
      partial: 38,
      sampled: 20,
      late: 12,
      redacted: 10,
      expired: 6,
      deleted: 5,
      simulated: 4,
    },
    statuses: { ok: 1150, error: 34 },
    last_run_at: "2026-09-26T16:58:00Z",
    delivery: { pending: 6, in_flight: 2, delivered: 1170, failed: 4, poison: 2 },
    oldest_unsettled_at: "2026-09-26T16:02:00Z",
    last_delivered_at: "2026-09-26T16:59:00Z",
    capture_policy: { mode: "metadata_only", agent_overrides: 2 },
    legal_hold: { active: false, since: null },
  }
  const deletions = {
    schema_version: "operator.evidence.deletions.v1",
    range,
    window_start: windowStart,
    window_end: OBSERVED_AT,
    observed_at: OBSERVED_AT,
    tombstones: {
      events: { forgotten: 12, expired: 31, purged: 9 },
      pending: 3,
      oldest_pending_at: "2026-09-26T15:30:00Z",
      last_event_at: "2026-09-26T16:10:00Z",
      tombstoned_memories: 52,
    },
    erasures: { pending: 1, running: 0, succeeded: 6, failed: 1, hold_blocked: 0 },
    jobs: [
      {
        id: "7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f",
        status: "failed",
        created_at: "2026-09-26T15:30:00Z",
        finished_at: "2026-09-26T15:32:00Z",
        receipts: [
          { store: "postgres", status: "verified", verified_absent_at: "2026-09-26T15:30:20Z" },
          { store: "objectstore", status: "verified", verified_absent_at: "2026-09-26T15:31:00Z" },
          { store: "clickhouse", status: "failed", verified_absent_at: null },
        ],
      },
      {
        id: "9b02aa11-0000-4000-8000-000000000000",
        status: "succeeded",
        created_at: "2026-09-26T14:00:00Z",
        finished_at: "2026-09-26T14:02:00Z",
        receipts: [{ store: "postgres", status: "verified", verified_absent_at: "2026-09-26T14:00:30Z" }],
      },
    ],
    jobs_truncated: false,
    audit: {
      entries: 1204,
      first_seq: 1,
      last_seq: 1204,
      continuity_ok: true,
      broken_at_seq: null,
      last_row_hash: "sha256:9f2c4a1f0b3d",
    },
  }
  return { summary, deletions }
}

export function groupedAgentPageFixture(agentPage, agent) {
  return {
    ...agentPage,
    data: [
      agent,
      {
        ...agent,
        id: "33333333-3333-4333-8333-333333333334",
        slug: "triage-agent",
        name: "Triage Agent",
        description: "Routes incoming questions to the right specialist.",
        tags: ["triage"],
        total_sessions: 18,
        total_memories: 54,
        total_tokens_used: 120334,
        last_active_at: "2026-09-26T16:42:00Z",
      },
      {
        ...agent,
        id: "33333333-3333-4333-8333-333333333335",
        slug: "billing-agent",
        name: "Billing Agent",
        description: "Reconciles invoices from the memory store.",
        default_provider: "anthropic",
        default_model: "claude-3-5-sonnet",
        tags: ["billing"],
        total_sessions: 9,
        total_memories: 21,
        total_tokens_used: 44120,
        last_active_at: "2026-09-26T15:30:00Z",
      },
    ],
    pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 3 },
  }
}

export function recallCandidateFixture() {
  return [
    {
      memory_id: "44444444-4444-4444-8444-444444444444",
      retrieval_rank: 3,
      final_rank: 2,
      delta_rank: 1,
      category: "preference",
      token_estimate: 612,
      exclusion: "included",
      score_schema: "composite.v1",
      composite_score: 0.91,
    },
    {
      memory_id: "45454545-4545-4545-8545-454545454545",
      retrieval_rank: 5,
      final_rank: null,
      delta_rank: -2,
      category: null,
      token_estimate: null,
      exclusion: "budget",
      score_schema: "composite.v1",
      composite_score: 0.41,
    },
  ]
}

export function memoryPageWithSession(org, memory) {
  return {
    data: [
      { ...memory, session_id: org.sessionId },
      {
        ...memory,
        id: org.memoryIdAlt,
        category: "factual",
        status: "archived",
        retrieval_count: 0,
        last_retrieved_at: null,
        session_id: org.sessionId,
      },
    ],
    pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 2 },
  }
}
