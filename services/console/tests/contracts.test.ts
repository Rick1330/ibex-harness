import { describe, expect, it } from "vitest"

import {
  ApiErrorSchema,
  OperatorAgentPageSchema,
  OperatorAgentSchema,
  OperatorContextSchema,
  OperatorDirectiveDetailSchema,
  OperatorDirectivePageSchema,
  OperatorEvidenceDeletionsSchema,
  OperatorEvidenceSummarySchema,
  OperatorMemoryDetailSchema,
  OperatorMemoryLineageSchema,
  OperatorMemoryPageSchema,
  OperatorMemorySchema,
  OperatorOverviewSchema,
  OperatorSessionLoginResponseSchema,
  OperatorSessionLogoutResponseSchema,
  OperatorSessionMeResponseSchema,
  OperatorSessionRecordDetailSchema,
  OperatorSessionRecordPageSchema,
  OperatorSessionRecordSchema,
  OperatorSessionRefreshResponseSchema,
  OperatorSessionSchema,
  OperatorTraceDetailSchema,
  OperatorTraceListSchema,
  OperatorTimeseriesSchema,
  PlatformHealthSchema,
  parseOperatorSession,
} from "../shared/operator/contracts"

function omitKey(value: object, key: string): Record<string, unknown> {
  return Object.fromEntries(Object.entries(value).filter(([name]) => name !== key))
}

const session = {
  auth: "cookie" as const,
  org_id: "11111111-1111-4111-8111-111111111111",
  sub: "user-1",
  provisional: false,
}

const health = {
  dependency_health: { api: "ok", postgres: "ok", auth: "ok", redis: "ok" },
  last_backup_at: null,
  last_restore_drill: null,
  retention_horizon_days: 90,
  ingestion_lag_seconds: null,
  dlq_depth: 0,
  degraded_mode: false,
  outbox_max_aggregate_seq: 12,
  deploy_image_digest: "sha256:abc",
  observed_at: "2026-09-26T12:00:00.000Z",
}

const context = {
  schema_version: "operator.context.v1",
  org_id: session.org_id,
  role: "admin",
  org_name: "Example",
  org_slug: "example",
  org_status: "active",
  observed_at: "2026-09-26T12:00:00.000Z",
}

const overview = {
  schema_version: "operator.overview.v1",
  org_id: session.org_id,
  org_name: "Example",
  org_slug: "example",
  org_status: "active",
  counts: { active_users: 3, agents: 7, active_agents: 4 },
  observed_at: "2026-09-26T12:00:00.000Z",
  completeness: "complete",
}

const traceList = {
  schema_version: "operator.trace-list.v1",
  query_grammar_version: "operator.trace-query.v1",
  items: [{
    trace_id: "trace-a",
    run_id: "11111111-1111-4111-8111-111111111111",
    request_id: "request-a",
    agent_id: null,
    session_id: null,
    checkpoint_id: null,
    status: "ok",
    error_code: null,
    started_at: "2026-09-26T12:00:00.000Z",
    ended_at: "2026-09-26T12:00:01.000Z",
    duration_ms: 1000,
    evidence: {
      schema_version: "evidence.v1",
      capture_mode: "metadata",
      completeness: "partial",
      sample_decision: "kept",
      freshness: "unknown",
      retention: "unknown",
      source: "postgres.evidence_runs",
      source_watermark: "not_provided",
      publication_state: "unavailable",
      ingestion_lag_ms: null,
      policy_version: "operator.trace-read.v1",
      observed_at: "2026-09-26T12:00:02.000Z",
    },
  }],
  next_cursor: null,
  truncated: false,
  matched_count: 1,
  returned_count: 1,
  observed_at: "2026-09-26T12:00:02.000Z",
  query_start: "2026-09-26T11:00:00.000Z",
  query_end: "2026-09-26T12:00:00.000Z",
  limit: 50,
}

const traceDetail = {
  ...traceList.items[0],
  schema_version: "operator.trace-detail.v1",
  unavailable_sections: [
    "spans",
    "candidates",
    "score_explanation",
    "directives",
    "tools",
    "content",
    "events",
    "assembly",
  ],
  spans: [],
  assembly: null,
  candidates: [],
  directive: null,
  tools: [],
  score_schema_note: null,
}

const agent = {
  id: "33333333-3333-4333-8333-333333333333",
  slug: "support-agent",
  name: "Support Agent",
  description: null,
  status: "active" as const,
  default_provider: "openai",
  default_model: "gpt-4.1",
  tags: ["prod"],
  total_sessions: 1,
  total_memories: 2,
  total_tokens_used: 3,
  last_active_at: null,
  created_at: "2026-09-26T12:00:00.000Z",
  updated_at: "2026-09-26T12:00:00.000Z",
}

const agentPage = {
  data: [agent],
  pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
}

const memory = {
  id: "44444444-4444-4444-8444-444444444444",
  agent_id: "33333333-3333-4333-8333-333333333333",
  session_id: null,
  category: "factual" as const,
  status: "active" as const,
  source: "extracted" as const,
  confidence: 0.8,
  usefulness_score: 0.5,
  content_tokens: 12,
  retrieval_count: 3,
  last_retrieved_at: null,
  pii_detected: false,
  pii_redacted: false,
  visibility: "agent" as const,
  pinned: false,
  tags: ["support"],
  lifecycle_revision: 1,
  tombstoned: false,
  expires_at: null,
  valid_from: "2026-11-02T12:00:00.000Z",
  valid_until: null,
  observed_at: "2026-11-02T12:00:00.000Z",
  created_at: "2026-11-02T12:00:00.000Z",
  updated_at: "2026-11-02T12:00:00.000Z",
}

const memoryPage = {
  data: [memory],
  pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
}

describe("operator response contracts", () => {
const sessionTurn = {
  id: "55555555-5555-4555-8555-555555555555",
  turn_index: 0,
  request_id: "req-1",
  input_tokens: 10,
  output_tokens: 20,
  model: "gpt-4.1",
  provider: "openai",
  latency_ms: 100,
  is_streaming: false,
  is_complete: true,
  created_at: "2026-11-02T12:00:00.000Z",
  trace: {
    trace_id: "4bf92f3577b34da6a3ce929d0e0e4736",
    run_id: "66666666-6666-4666-8666-666666666666",
    completeness: "complete" as const,
    status: "ok" as const,
    error_code: null,
    started_at: "2026-11-02T12:00:00.000Z",
    ended_at: "2026-11-02T12:00:01.000Z",
  },
}

const operatorSession = {
  id: "77777777-7777-4777-8777-777777777777",
  agent_id: "33333333-3333-4333-8333-333333333333",
  external_id: "ext-1",
  status: "active" as const,
  model: "gpt-4.1",
  provider: "openai",
  directive_version_id: null,
  turn_count: 1,
  total_input_tokens: 10,
  total_output_tokens: 20,
  total_latency_ms: 100,
  last_extracted_turn: 0,
  lifecycle_revision: 1,
  evidence_fence_version: 1,
  created_at: "2026-11-02T12:00:00.000Z",
  updated_at: "2026-11-02T12:00:01.000Z",
  completed_at: null,
}

const sessionDetail = {
  ...operatorSession,
  turns: [sessionTurn],
  turns_truncated: false,
}

const sessionPage = {
  data: [operatorSession],
  pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
}

const directive = {
  id: "11111111-1111-4111-8111-111111111111",
  agent_id: "22222222-2222-4222-8222-222222222222",
  agent_name: "Support triage",
  agent_slug: "support-triage",
  is_active: true,
  injection_mode: "system_first" as const,
  active_version_num: 2,
  version_count: 3,
  last_version_at: "2026-11-01T12:00:00.000Z",
  updated_at: "2026-11-02T12:00:00.000Z",
}

const evidenceSummary = {
  schema_version: "operator.evidence.summary.v1" as const,
  range: "7d" as const,
  window_start: "2026-10-26T12:00:00.000Z",
  window_end: "2026-11-02T12:00:00.000Z",
  observed_at: "2026-11-02T12:00:00.000Z",
  runs_total: 18,
  capture_complete_runs: 14,
  completeness: {
    complete: 14,
    partial: 3,
    sampled: 1,
    late: 0,
    redacted: 0,
    expired: 0,
    deleted: 0,
    simulated: 0,
  },
  statuses: { ok: 16, error: 2 },
  last_run_at: "2026-11-02T11:55:00.000Z",
  delivery: { pending: 2, in_flight: 0, delivered: 15, failed: 0, poison: 1 },
  oldest_unsettled_at: "2026-11-02T11:30:00.000Z",
  last_delivered_at: "2026-11-02T11:58:00.000Z",
  capture_policy: { mode: "metadata_only" as const, agent_overrides: 0 },
  legal_hold: { active: false, since: null },
}

  it("accepts the stable session and health shapes", () => {
    expect(parseOperatorSession(session).org_id).toBe(session.org_id)
    expect(PlatformHealthSchema.parse(health).dependency_health.redis).toBe("ok")
  })

  it("rejects omission of required response fields that previously had Pydantic defaults", () => {
    expect(() => OperatorOverviewSchema.parse(omitKey(overview, "schema_version"))).toThrow()
    expect(() => OperatorOverviewSchema.parse(omitKey(overview, "completeness"))).toThrow()
    expect(() => PlatformHealthSchema.parse(omitKey(health, "degraded_mode"))).toThrow()
    expect(() => PlatformHealthSchema.parse(omitKey(health, "retention_horizon_days"))).toThrow()
  })

  it("keeps optional response fields optional where the API allows omission", () => {
    const login = {
      status: "ok",
      provisional: false,
      org_id: session.org_id,
      csrf_token: "csrf-token",
    }
    expect(OperatorSessionLoginResponseSchema.parse(login)).toEqual(login)
    expect(() => OperatorSessionLoginResponseSchema.parse({ ...login, warning: null })).not.toThrow()
    expect(() => OperatorSessionLoginResponseSchema.parse(omitKey(login, "csrf_token"))).toThrow()

    const envelope = {
      error: {
        code: "INVALID_SESSION",
        message: "Session required",
        request_id: "req-1",
        timestamp: "2026-11-23T12:00:00.000Z",
      },
    }
    expect(ApiErrorSchema.parse(envelope)).toEqual(envelope)
    expect(() =>
      ApiErrorSchema.parse({
        error: {
          ...envelope.error,
          detail: null,
          docs_url: null,
          field_errors: null,
        },
      }),
    ).not.toThrow()
  })

  it("accepts versioned D1 DTOs and rejects secrets or unsupported metrics", () => {
    expect(OperatorContextSchema.parse(context).role).toBe("admin")
    expect(OperatorOverviewSchema.parse(overview).counts.active_agents).toBe(4)
    expect(() => OperatorContextSchema.parse({ ...context, access_token: "secret" })).toThrow()
    expect(() => OperatorOverviewSchema.parse({ ...overview, estimated_cost_usd: 0 })).toThrow()
  })

  it("rejects unknown session fields", () => {
    expect(() => parseOperatorSession({ ...session, token: "secret" })).toThrow()
  })

  it("rejects malformed tenant identity and health timestamps", () => {
    expect(() => OperatorSessionSchema.parse({ ...session, org_id: "org-a" })).toThrow()
    expect(() => PlatformHealthSchema.parse({ ...health, observed_at: "not-a-time" })).toThrow()
  })

  it("accepts metadata-only D2 state and rejects content-bearing or unknown fields", () => {
    expect(OperatorTraceListSchema.parse(traceList).items[0]?.evidence.source).toBe(
      "postgres.evidence_runs",
    )
    expect(OperatorTraceDetailSchema.parse(traceDetail).unavailable_sections).toContain("content")
    expect(() =>
      OperatorTraceListSchema.parse({ ...traceList, prompt: "<script>alert(1)</script>" }),
    ).toThrow()
    expect(() =>
      OperatorTraceListSchema.parse({
        ...traceList,
        items: [
          {
            ...traceList.items[0],
            evidence: { ...traceList.items[0].evidence, source_watermark: "guess" },
          },
        ],
      }),
    ).toThrow()
  })

  it("accepts the operator agent projection and page", () => {
    expect(OperatorAgentSchema.parse(agent).slug).toBe("support-agent")
    expect(OperatorAgentPageSchema.parse(agentPage).pagination.has_more).toBe(false)
  })

  it("rejects tenant authority, unsupported status, and malformed identity", () => {
    expect(() => OperatorAgentSchema.parse({ ...agent, org_id: session.org_id })).toThrow()
    expect(() => OperatorAgentSchema.parse({ ...agent, status: "draining" })).toThrow()
    expect(() => OperatorAgentSchema.parse({ ...agent, id: "agent-1" })).toThrow()
    expect(() => OperatorAgentSchema.parse({ ...agent, slug: "Support Agent" })).toThrow()
  })

  it("rejects unknown pagination fields", () => {
    expect(() =>
      OperatorAgentPageSchema.parse({
        ...agentPage,
        pagination: { ...agentPage.pagination, cursor: "x" },
      }),
    ).toThrow()
  })

  it("accepts the metadata-only operator memory projection", () => {
    expect(OperatorMemorySchema.parse(memory).content_tokens).toBe(12)
    expect(OperatorMemoryPageSchema.parse(memoryPage).data[0]?.tags).toEqual(["support"])
  })

  it("accepts the memory lineage block and rejects notes", () => {
    const target = {
      id: "55555555-5555-4555-8555-555555555555",
      status: "active" as const,
      tombstoned: false,
    }
    const lineage = {
      superseded_by: target,
      merged_into: null,
      tip: target,
      replaces: [],
      replaced_by: [
        {
          memory_id: "55555555-5555-4555-8555-555555555555",
          relationship_type: "supersedes" as const,
          confidence: 0.9,
          created_at: "2026-11-02T12:00:00.000Z",
          status: "active" as const,
          tombstoned: false,
        },
      ],
      edges_truncated: false,
    }

    const lifecycle = { events: [], truncated: false }
    const parsed = OperatorMemoryDetailSchema.parse({ ...memory, lineage, lifecycle })
    expect(parsed.lineage.replaced_by[0]?.relationship_type).toBe("supersedes")
    expect(parsed.lineage.tip?.id).toBe(target.id)
    expect(parsed.lineage.tip?.tombstoned).toBe(false)
    expect(() => OperatorMemoryLineageSchema.parse(omitKey(lineage, "edges_truncated"))).toThrow()
    // Free-text notes and content must not be accepted.
    expect(() =>
      OperatorMemoryDetailSchema.parse({
        ...memory,
        lineage: {
          ...lineage,
          replaced_by: [{ ...lineage.replaced_by[0], resolution_notes: "quoted content" }],
        },
        lifecycle,
      }),
    ).toThrow()
    expect(() =>
      OperatorMemoryDetailSchema.parse({
        ...memory,
        lineage: { ...lineage, content: "leak" },
        lifecycle,
      }),
    ).toThrow()
    // The list projection stays lineage-free.
    expect(() => OperatorMemorySchema.parse({ ...memory, lineage })).toThrow()
  })

  it("rejects content, tenant authority, and malformed memory fields", () => {
    expect(() => OperatorMemorySchema.parse({ ...memory, content: "leak" })).toThrow()
    expect(() => OperatorMemorySchema.parse({ ...memory, org_id: session.org_id })).toThrow()
    expect(() => OperatorMemorySchema.parse({ ...memory, metadata: {} })).toThrow()
    expect(() => OperatorMemorySchema.parse({ ...memory, status: "draining" })).toThrow()
    expect(() => OperatorMemorySchema.parse({ ...memory, confidence: 1.5 })).toThrow()
  })

  it("accepts the metadata-only session projection, page, and turn trace", () => {
    expect(OperatorSessionRecordSchema.parse(operatorSession).turn_count).toBe(1)
    expect(OperatorSessionRecordPageSchema.parse(sessionPage).data).toHaveLength(1)
    const detail = OperatorSessionRecordDetailSchema.parse(sessionDetail)
    expect(detail.turns[0]?.trace?.trace_id).toBe(sessionTurn.trace.trace_id)
  })

  it("accepts a turn without evidence and rejects content or hashes", () => {
    const untraced = { ...sessionDetail, turns: [{ ...sessionTurn, trace: null }] }
    expect(OperatorSessionRecordDetailSchema.parse(untraced).turns[0]?.trace).toBeNull()
    expect(() => OperatorSessionRecordDetailSchema.parse({ ...sessionDetail, content: "leak" })).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({ ...sessionDetail, messages_hash: "hash" }),
    ).toThrow()
    expect(() =>
      OperatorSessionRecordSchema.parse({ ...operatorSession, org_id: session.org_id }),
    ).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({ ...sessionDetail, status: "deleted" }),
    ).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({
        ...sessionDetail,
        turns: Array.from({ length: 501 }, () => sessionTurn),
      }),
    ).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({
        ...sessionDetail,
        turns: [{ ...sessionTurn, trace: { ...sessionTurn.trace, status: "pending" } }],
      }),
    ).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({
        ...sessionDetail,
        turns: [{ ...sessionTurn, request_id: "" }],
      }),
    ).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({ ...sessionDetail, turns_truncated: "no" }),
    ).toThrow()
  })

  it("measures tag length in code points, like the API", () => {
    // Python len() and Pydantic max_length count code points; a 64-code-point
    // emoji tag is 128 UTF-16 units, so a naive .max(64) would reject a value
    // the API accepts and turn the list into a 502.
    const emojiTag = "🧠".repeat(64)
    expect(OperatorMemorySchema.parse({ ...memory, tags: [emojiTag] }).tags).toEqual([emojiTag])
    expect(() =>
      OperatorMemorySchema.parse({ ...memory, tags: ["🧠".repeat(65)] }),
    ).toThrow()
    expect(() =>
      OperatorMemorySchema.parse({ ...memory, tags: Array.from({ length: 33 }, () => "tag") }),
    ).toThrow()
  })

  it("accepts the model-name bound the proxy enforces", () => {
    // services/proxy validation.MaxModelNameLength is 256 bytes and the saved
    // value is passed through unchanged, so the projection must not be narrower.
    const model = "m".repeat(256)
    expect(OperatorSessionRecordSchema.parse({ ...operatorSession, model }).model).toHaveLength(256)
    expect(() => OperatorSessionRecordSchema.parse({ ...operatorSession, model: "m".repeat(257) })).toThrow()
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({
        ...sessionDetail,
        turns: [{ ...sessionTurn, model }],
      }),
    ).not.toThrow()
  })

  it("accepts the deletion evidence contract and rejects payloads", () => {
    const deletions = {
      schema_version: "operator.evidence.deletions.v1" as const,
      range: "7d" as const,
      window_start: "2026-10-26T12:00:00.000Z",
      window_end: "2026-11-02T12:00:00.000Z",
      observed_at: "2026-11-02T12:00:00.000Z",
      tombstones: {
        events: { forgotten: 3, expired: 1, purged: 0 },
        pending: 2,
        oldest_pending_at: "2026-11-02T10:00:00.000Z",
        last_event_at: "2026-11-02T11:00:00.000Z",
        tombstoned_memories: 9,
      },
      erasures: { pending: 0, running: 0, succeeded: 1, failed: 0, hold_blocked: 1 },
      jobs: [
        {
          id: "11111111-1111-4111-8111-111111111111",
          status: "hold_blocked" as const,
          created_at: "2026-11-02T09:00:00.000Z",
          finished_at: null,
          receipts: [
            { store: "postgres" as const, status: "verified" as const, verified_absent_at: "2026-11-02T09:30:00.000Z" },
            { store: "redis" as const, status: "pending" as const, verified_absent_at: null },
          ],
        },
      ],
      jobs_truncated: false,
      audit: {
        entries: 4,
        first_seq: 1,
        last_seq: 4,
        continuity_ok: true,
        broken_at_seq: null,
        last_row_hash: "a".repeat(64),
      },
    }

    const parsed = OperatorEvidenceDeletionsSchema.parse(deletions)
    expect(parsed.tombstones.events.forgotten).toBe(3)
    expect(parsed.audit.continuity_ok).toBe(true)
    expect(() => OperatorEvidenceDeletionsSchema.parse(omitKey(deletions, "jobs_truncated"))).toThrow()
    expect(() =>
      OperatorEvidenceDeletionsSchema.parse({
        ...deletions,
        audit: omitKey(deletions.audit, "continuity_ok"),
      }),
    ).toThrow()
    // A ledger payload, a hold reason, or an unknown store must not pass.
    expect(() =>
      OperatorEvidenceDeletionsSchema.parse({ ...deletions, audit: { ...deletions.audit, payload: {} } }),
    ).toThrow()
    expect(() =>
      OperatorEvidenceDeletionsSchema.parse({ ...deletions, legal_hold: { reason: "litigation" } }),
    ).toThrow()
    expect(() =>
      OperatorEvidenceDeletionsSchema.parse({
        ...deletions,
        jobs: [{ ...deletions.jobs[0], receipts: [{ store: "s3", status: "verified", verified_absent_at: null }] }],
      }),
    ).toThrow()
  })

  it("accepts the directive contract and rejects instruction text", () => {
    const page = {
      data: [directive],
      pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
      observed_at: "2026-11-02T12:00:00.000Z",
    }
    const detail = {
      ...directive,
      versions: [
        {
          version_num: 2,
          content_digest: "abcdef012345",
          content_bytes: 1024,
          created_by: null,
          created_at: "2026-10-30T12:00:00.000Z",
          is_live: true,
        },
      ],
      usage: [{ version_num: 2, sessions: 12, last_session_at: null }],
      versions_truncated: false,
      usage_truncated: false,
      usage_total_sessions: 12,
      usage_range: "7d",
      usage_window_start: "2026-10-26T12:00:00.000Z",
      observed_at: "2026-11-02T12:00:00.000Z",
      active_version_missing: false,
    }

    expect(OperatorDirectivePageSchema.parse(page).data[0]?.active_version_num).toBe(2)
    const parsed = OperatorDirectiveDetailSchema.parse(detail)
    expect(parsed.versions[0]?.is_live).toBe(true)
    expect(parsed.usage[0]?.sessions).toBe(12)
    // Instruction text and an unknown range must not pass.
    expect(() =>
      OperatorDirectiveDetailSchema.parse({
        ...detail,
        versions: [{ ...detail.versions[0], content: "secret instruction" }],
      }),
    ).toThrow()
    expect(() => OperatorDirectiveDetailSchema.parse({ ...detail, usage_range: "90d" })).toThrow()
    expect(() => OperatorDirectivePageSchema.parse({ ...page, data: [{ ...directive, content: "x" }] })).toThrow()
  })

  it("accepts the evidence summary contract and rejects verdict language", () => {
    const parsed = OperatorEvidenceSummarySchema.parse(evidenceSummary)
    expect(parsed.capture_complete_runs).toBe(14)
    expect(parsed.completeness.complete).toBe(14)
    // Delivery is a separate axis: a complete capture with a poison row is legal.
    expect(parsed.delivery.poison).toBe(1)
    expect(() =>
      OperatorEvidenceSummarySchema.parse({ ...evidenceSummary, certified: true }),
    ).toThrow()
    expect(() =>
      OperatorEvidenceSummarySchema.parse({ ...evidenceSummary, range: "90d" }),
    ).toThrow()
    expect(() =>
      OperatorEvidenceSummarySchema.parse({
        ...evidenceSummary,
        completeness: { ...evidenceSummary.completeness, complete: -1 },
      }),
    ).toThrow()
    expect(() =>
      OperatorEvidenceSummarySchema.parse({
        ...evidenceSummary,
        capture_policy: { mode: "everything", agent_overrides: 0 },
      }),
    ).toThrow()
  })

  it("counts model-name length in code points, like the API", () => {
    // 256 code points outside the BMP are 512 UTF-16 units; the API accepts them
    // and a naive .max(256) would turn the session read into a 502.
    const model = "🧠".repeat(256)
    expect(OperatorSessionRecordSchema.parse({ ...operatorSession, model }).model).toBe(model)
    expect(() =>
      OperatorSessionRecordDetailSchema.parse({
        ...sessionDetail,
        turns: [{ ...sessionTurn, model }],
      }),
    ).not.toThrow()
    expect(() =>
      OperatorSessionRecordSchema.parse({ ...operatorSession, model: "🧠".repeat(257) }),
    ).toThrow()
  })
})

describe("session response contracts", () => {
  const login = {
    status: "ok",
    provisional: false,
    org_id: session.org_id,
    csrf_token: "csrf-token",
  }
  const refresh = {
    status: "ok",
    provisional: false,
    org_id: session.org_id,
    csrf_token: "csrf-token",
  }
  const logout = { status: "ok" }

  it("accepts valid generated login, refresh, logout, and me shapes", () => {
    expect(OperatorSessionLoginResponseSchema.parse(login)).toEqual(login)
    expect(OperatorSessionRefreshResponseSchema.parse(refresh)).toEqual(refresh)
    expect(OperatorSessionLogoutResponseSchema.parse(logout)).toEqual(logout)
    expect(OperatorSessionMeResponseSchema.parse(session)).toEqual(session)
  })

  it("rejects missing required fields and non-UUID organization IDs", () => {
    expect(() => OperatorSessionLoginResponseSchema.parse(omitKey(login, "csrf_token"))).toThrow()
    expect(() => OperatorSessionLoginResponseSchema.parse({ ...login, org_id: "org-a" })).toThrow()

    expect(() =>
      OperatorSessionRefreshResponseSchema.parse(omitKey(refresh, "provisional")),
    ).toThrow()
    expect(() => OperatorSessionRefreshResponseSchema.parse({ ...refresh, org_id: "org-a" })).toThrow()

    expect(() => OperatorSessionLogoutResponseSchema.parse({})).toThrow()
    expect(() => OperatorSessionLogoutResponseSchema.parse({ status: "signed_out" })).toThrow()

    expect(() => OperatorSessionMeResponseSchema.parse(omitKey(session, "provisional"))).toThrow()
    expect(() => OperatorSessionMeResponseSchema.parse({ ...session, org_id: "org-a" })).toThrow()
  })
})

describe("timeseries contract", () => {
  const timeseries = {
    schema_version: "operator.timeseries.read.v1",
    metric: "runs",
    bucket: "1h",
    sampled: false,
    sample_reason: null,
    from: "2026-11-23T12:00:00Z",
    to: "2026-11-23T15:00:00Z",
    observed_at: "2026-11-23T15:05:00Z",
    series: [
      {
        key: "runs",
        label: "Runs",
        unit: "runs",
        bucket: "1h",
        covers_from: "2026-11-23T12:00:00Z",
        points: [{ at: "2026-11-23T12:00:00Z", value: 12, n: 12, complete: true }],
      },
      {
        key: "errors",
        label: "Errored",
        unit: "count",
        bucket: "1h",
        covers_from: "2026-11-23T12:00:00Z",
        points: [{ at: "2026-11-23T12:00:00Z", value: 1, n: 1, complete: true }],
      },
    ],
  }

  it("accepts the frozen shape with the required covers_from timestamp", () => {
    const parsed = OperatorTimeseriesSchema.parse(timeseries)
    expect(parsed.metric).toBe("runs")
    expect(parsed.series[0]?.covers_from).toBe("2026-11-23T12:00:00Z")
    expect(parsed.series[1]?.covers_from).toBe("2026-11-23T12:00:00Z")
  })

  it("rejects an unknown metric, bucket, or schema version", () => {
    expect(() => OperatorTimeseriesSchema.parse({ ...timeseries, metric: "tokens" })).toThrow()
    expect(() => OperatorTimeseriesSchema.parse({ ...timeseries, bucket: "7m" })).toThrow()
    expect(() =>
      OperatorTimeseriesSchema.parse({ ...timeseries, schema_version: "operator.timeseries.read" }),
    ).toThrow()
    expect(() => OperatorTimeseriesSchema.parse({ ...timeseries, sample_reason: "" })).toThrow()
  })

  it("rejects a series missing covers_from or with a null covers_from", () => {
    expect(() =>
      OperatorTimeseriesSchema.parse({
        ...timeseries,
        series: [omitKey(timeseries.series[0]!, "covers_from")],
      }),
    ).toThrow()
    expect(() =>
      OperatorTimeseriesSchema.parse({
        ...timeseries,
        series: [{ ...timeseries.series[0]!, covers_from: null }],
      }),
    ).toThrow()
  })

  it("rejects a negative value and an extra field", () => {
    expect(() =>
      OperatorTimeseriesSchema.parse({
        ...timeseries,
        series: [{ ...timeseries.series[0], points: [{ at: timeseries.from, value: -1, n: 0, complete: true }] }],
      }),
    ).toThrow()
    expect(() => OperatorTimeseriesSchema.parse({ ...timeseries, certified: true })).toThrow()
  })

  it("rejects a series above the 4096-point wire bound", () => {
    const point = timeseries.series[0]!.points[0]!
    expect(() =>
      OperatorTimeseriesSchema.parse({
        ...timeseries,
        series: [
          {
            ...timeseries.series[0],
            points: Array.from({ length: 4097 }, () => point),
          },
        ],
      }),
    ).toThrow()
  })
})
