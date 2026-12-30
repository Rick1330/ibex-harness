import { requiredSample, ownValue } from "../../../app/data/samples";
import {
  zCursorPageOperatorAgent,
  zCursorPageOperatorMemory,
  zCursorPageOperatorSession,
  zOperatorDirectivePage,
  zOperatorTraceListResponse,
  zOperatorTraceDetailResponse,
  zOperatorOverviewResponse,
} from "../../../../services/console/shared/operator/generated/zod.gen";
import { auditEvents } from "../../../../services/console/app/lib/audit-preview";
import { incidents } from "../../../../services/console/app/lib/incident-preview";
import tables from "../../../app/data/tables.json";
import type { Sample } from "../../../app/data/console";
// Build-only adapters. Synthetic ids and timestamps never refer to an operator tenant.
const at = "2026-11-21T11:52:10Z";
const date = (value: string) =>
  new Date(
    value.includes(":")
      ? "2026-11-21T" + value + ":00Z"
      : value + " 2026 00:00 UTC",
  ).toISOString();
const uuid = (key: string) => key + "-7f31-4b6e-9d2a-60c1b84e5a07";
const numeric = (s: string) => Number(s.replaceAll(",", ""));
const page = (data: unknown[]) => ({
  data,
  pagination: {
    has_more: false,
    total_count: data.length,
    next_cursor: null,
    prev_cursor: null,
  },
});
const agents = zCursorPageOperatorAgent.parse(
  page(
    tables.agents.rows.map(({ id, fields: f }, i) => ({
      id: uuid("3f1e2d" + (76 + i).toString(16)),
      name: f.Agent,
      slug: id,
      description: null,
      default_model: f.Model,
      default_provider: f.Provider,
      created_at: "2026-09-01T00:00:00Z",
      updated_at: at,
      last_active_at: null,
      status:
        ownValue(
          { "fraud-sentinel": "paused", "warranty-desk": "archived" } as Record<
            string,
            string
          >,
          id,
        ) ?? "active",
      tags: [],
      total_sessions: numeric(f["Sessions, 24 h"]),
      total_memories: numeric(f.Memories),
      total_tokens_used: Math.round(Number.parseFloat(f.Tokens) * 1e6),
    })),
  ),
);
function agent(name: string) {
  return requiredSample(agents.data.find((a) => a.name === name));
}
const sessions = zCursorPageOperatorSession.parse(
  page(
    tables.sessions.rows.map(({ id, fields: f }) => {
      const a = agent(f.Agent),
        created = date(f.When),
        total = Math.round(Number.parseFloat(f.Tokens) * 1000),
        input = id === "7c3f9e21" ? 39936 : Math.round(total * 0.8);
      return {
        agent_id: a.id,
        id: uuid(id),
        created_at: created,
        updated_at: at,
        completed_at: f.Status === "completed" ? at : null,
        directive_version_id: null,
        evidence_fence_version: 6,
        external_id: null,
        last_extracted_turn: 0,
        lifecycle_revision: 1,
        model: a.default_model,
        provider: a.default_provider,
        status: f.Status === "errored" ? "error" : f.Status,
        total_input_tokens: input,
        total_output_tokens: id === "7c3f9e21" ? 9425 : total - input,
        turn_count: Number(f.Turns),
        total_latency_ms: Math.round(Number.parseFloat(f.Latency) * 1000),
      };
    }),
  ),
);
const memories = zCursorPageOperatorMemory.parse(
  page(
    tables.memories.rows.map(({ id, fields: f }) => {
      const deleted = f.Status === "deleted",
        created = deleted ? at : date(f.Created),
        source = /[0-9a-f]{8}/.exec(f["Extracted from"])?.[0];
      return {
        id: uuid(id),
        agent_id: agent(f.Agent).id,
        category: f.Category,
        confidence: deleted ? 0 : Number(f.Confidence),
        content_tokens: deleted ? 0 : Math.ceil(f.Memory.length / 4),
        created_at: created,
        expires_at: null,
        last_retrieved_at: null,
        lifecycle_revision: 1,
        observed_at: at,
        pii_detected: f.Tags.includes("PII"),
        pii_redacted: false,
        pinned: id === "8e2c4a1f",
        retrieval_count: Number(f.Retrieved),
        session_id: source ? uuid(source) : null,
        source: source ? "extracted" : "imported",
        status: f.Status === "merged" ? "merged_into" : f.Status,
        tags: deleted ? [] : f.Tags.split(" "),
        tombstoned: deleted,
        updated_at: at,
        usefulness_score: deleted ? 0 : Number(f.Confidence),
        valid_from: created,
        valid_until: null,
        visibility: "org",
      };
    }),
  ),
);
const directives = zOperatorDirectivePage.parse({
  ...page(
    tables.directives.rows.map(({ fields: f }, i) => ({
      id: uuid("beef000" + i),
      active_version_num: Number(f.Live.slice(1)),
      agent_id: agent(f.Agent).id,
      agent_name: f.Agent,
      agent_slug: agent(f.Agent).slug,
      injection_mode:
        f.Injection === "user_prefix" ? "user_prepend" : f.Injection,
      is_active: true,
      last_version_at: date(f.Updated),
      updated_at: at,
      version_count: Number(f.Versions),
    })),
  ),
  observed_at: at,
});
function traceStatus(timeout: boolean) {
  return timeout
    ? { status: "error", error_code: "model_timeout" }
    : { status: "ok", error_code: null };
}
function trace({ id, fields: f }: Sample) {
  const start = Date.parse(date(requiredSample(f.At))),
    ms = Math.round(Number.parseFloat(requiredSample(f.Duration)) * 1000),
    failed = id === "c41d09aa";
  const time = (offset: number) => new Date(start + offset).toISOString();
  const points = failed
    ? [0, 9, 135, ms]
    : [0, 8, 40 + Number(f.Recall) * 9, ms - 12, ms];
  const spans = points.slice(1).map((end, i) => ({
    operation_kind: [
      "Directive resolution",
      "Context assembly",
      "Model call",
      "Evidence delivery",
    ].at(i),
    started_at: time(requiredSample(points.at(i))),
    ended_at: time(end),
    ...traceStatus(failed && i === 2),
    span_id: id + "-" + i,
    parent_span_id: null,
  }));
  const item = {
    agent_id: agent(requiredSample(f.Agent)).id,
    checkpoint_id: null,
    duration_ms: ms,
    started_at: time(0),
    ended_at: time(ms),
    ...traceStatus(failed),
    request_id: "req_" + id,
    trace_id: id,
    run_id: uuid(id),
    session_id: failed ? uuid("5e1a7c39") : null,

    evidence: {
      capture_mode: "metadata",
      completeness: f.Evidence,
      freshness: "fresh",
      ingestion_lag_ms: 8800,
      observed_at: at,
      policy_version: "operator.trace-read.v1",
      publication_state: failed ? "poison" : "published",
      retention: "unknown",
      sample_decision: "keep",
      schema_version: "v1",
      source: "postgres.evidence_runs",
      source_watermark: "outbox:48213",
    },
  };
  return zOperatorTraceDetailResponse.parse({
    ...item,
    spans,
    schema_version: "operator.trace-detail.v1",
    assembly: null,
    candidates: [],
    directive: null,
    score_schema_note: null,
    tools: [],
    unavailable_sections: [
      "content",
      "tools",
      "candidates",
      "assembly",
      "directives",
    ],
  });
}
const traces = tables.explore.rows.map(trace);
const explore = zOperatorTraceListResponse.parse({
  items: traces.map((t) =>
    Object.fromEntries(
      Object.entries(t).filter(
        ([k]) =>
          ![
            "assembly",
            "candidates",
            "directive",
            "score_schema_note",
            "schema_version",
            "spans",
            "tools",
            "unavailable_sections",
          ].includes(k),
      ),
    ),
  ),
  limit: 100,
  matched_count: traces.length,
  next_cursor: null,
  observed_at: at,
  query_end: at,
  query_start: "2026-11-20T11:52:10Z",
  query_grammar_version: "operator.trace-query.v1",
  returned_count: traces.length,
  schema_version: "operator.trace-list.v1",
  truncated: false,
});
const overview = zOperatorOverviewResponse.parse({
  completeness: "complete",
  counts: { active_agents: 19, agents: 24, active_users: 14 },
  observed_at: at,
  org_id: uuid("da7a0001"),
  org_name: "Helio Commerce",
  org_slug: "helio-commerce",
  org_status: "active",
  schema_version: "operator.overview.v1",
});
export default defineEventHandler(() => ({
  agents,
  sessions,
  memories,
  directives,
  explore,
  overview,
  traces,
  illustrations: {
    ...tables,
    evidence: {
      ...tables.evidence,
      rows: traces.map(({ trace_id, evidence, started_at }) => ({
        id: trace_id,
        fields: {
          Trace: trace_id,
          Evidence: evidence.completeness,
          Publication: evidence.publication_state,
          Capture: evidence.capture_mode,
          At: started_at.slice(11, 16),
          Source: evidence.source,
          Policy: evidence.policy_version,
        },
      })),
    },
    "audit-log": {
      ...tables["audit-log"],
      rows: [
        ...tables["audit-log"].rows.map((r) => ({
          ...r,
          fields: {
            ...r.fields,
            Outcome: "applied",
            Origin: r.id === "erasure" ? "system" : "console",
          },
        })),
        ...auditEvents.map((e) => ({
          id: e.id,
          fields: {
            Action: e.action,
            Actor: e.actor.name,
            Target: e.target.name,
            Detail: e.summary,
            When: e.at.slice(5, 16).replace("T", " "),
            Outcome: e.result,
            Origin: e.origin,
            Evidence: e.evidence,
            Request: e.requestId,
            Effects: String(e.idempotency.effects),
            "Duplicates suppressed": String(e.idempotency.duplicates),
            "Fields withheld": String(e.request.redactions.length),
          },
        })),
      ],
    },
    incidents: {
      ...tables.incidents,
      rows: [
        ...tables.incidents.rows.map((r, i) => ({
          ...r,
          fields: {
            ...r.fields,
            Owner: i === 1 ? "Unassigned" : "Platform on-call",
            State: i === 2 ? "resolved" : "investigating",
            Service: requiredSample(["Evidence", "Relay", "Recall"].at(i)),
          },
        })),
        ...incidents.map((e) => ({
          id: e.id,
          fields: {
            Incident: e.title,
            Severity: e.severity,
            Opened: e.startedAt.slice(5, 16).replace("T", " "),
            State: e.state,
            Owner: e.owner || "Unassigned",
            Service: e.service,
            Impact: e.impactSummary,
            Responders:
              e.responders.map((r) => r.name).join(", ") || "Unassigned",
            "Latest update": e.timeline.at(-1)?.action || e.state,
          },
        })),
      ],
    },
  },
}));
