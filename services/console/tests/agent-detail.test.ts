import { describe, expect, it } from "vitest"

import {
  agentBehaviorKpis,
  agentHeaderChips,
  agentTabFromPath,
  agentTabHrefs,
  agentTabLabel,
  captureModeLabel,
  directiveUsageBars,
  directiveVersionRows,
  effectiveCaptureMode,
  outcomeCompare,
  OUTCOME_CAUSALITY_SOURCE,
} from "../app/lib/agent-detail"
import {
  AGENT_ACTIVITY_FIXTURE,
  AGENT_CONFIGURATION_FIXTURE,
  bucketTimestamps,
  positionPercent,
  proposedActivityFor,
  proposedAgentMismatch,
  proposedConfigurationMismatch,
  proposedDirectiveMismatch,
  AGENT_DIRECTIVE_FIXTURE,
  ProposedAgentActivitySchema,
  ProposedAgentConfigurationSchema,
  ProposedAgentDirectiveSchema,
} from "../app/lib/agent-content"
import { OperatorAgentSchema, OperatorDirectiveDetailSchema } from "../shared/operator/contracts"

const AGENT = "33333333-3333-4333-8333-333333333333"
const OTHER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

function agent(overrides: Record<string, unknown> = {}) {
  return OperatorAgentSchema.parse({
    id: AGENT,
    slug: "support-agent",
    name: "Support Agent",
    description: null,
    status: "active",
    default_provider: "openai",
    default_model: "gpt-4.1",
    tags: ["prod"],
    total_sessions: 42,
    total_memories: 7,
    total_tokens_used: 901_234,
    last_active_at: "2026-11-24T11:00:00.000Z",
    created_at: "2026-11-01T00:00:00.000Z",
    updated_at: "2026-11-24T11:00:00.000Z",
    ...overrides,
  })
}

function directiveDetail() {
  return OperatorDirectiveDetailSchema.parse({
    id: "11111111-1111-4111-8111-111111111111",
    agent_id: AGENT,
    agent_name: "Support Agent",
    agent_slug: "support-agent",
    is_active: true,
    injection_mode: "system_first",
    active_version_num: 4,
    version_count: 3,
    last_version_at: "2026-11-18T09:00:00.000Z",
    updated_at: "2026-11-18T09:00:00.000Z",
    versions: [
      { version_num: 4, content_digest: "d4", content_bytes: 120, created_by: null, created_at: "2026-11-18T09:00:00.000Z", is_live: true },
      { version_num: 3, content_digest: "d3", content_bytes: 110, created_by: null, created_at: "2026-11-02T14:22:00.000Z", is_live: false },
      { version_num: 2, content_digest: "d2", content_bytes: 100, created_by: null, created_at: "2026-10-21T08:03:00.000Z", is_live: false },
    ],
    versions_truncated: false,
    usage: [
      { version_num: 4, sessions: 1042, last_session_at: "2026-11-24T11:00:00.000Z" },
      { version_num: 3, sessions: 242, last_session_at: "2026-11-17T11:00:00.000Z" },
    ],
    usage_truncated: false,
    usage_total_sessions: 1284,
    usage_range: "7d",
    usage_window_start: "2026-11-17T12:00:00.000Z",
    observed_at: "2026-11-24T12:00:00.000Z",
    active_version_missing: false,
  })
}

describe("agent tabs", () => {
  it("maps the path to a tab and back to a route", () => {
    expect(agentTabFromPath("/agents/abc")).toBe("behavior")
    expect(agentTabFromPath("/agents/abc/sessions")).toBe("sessions")
    expect(agentTabFromPath("/agents/abc/directive")).toBe("directive")
    expect(agentTabHrefs("abc", "/agents").sessions).toBe("/agents/abc/sessions")
    expect(agentTabHrefs("abc", "/sessions?status=error").memories).toBe(
      "/agents/abc/memories?return=%2Fsessions%3Fstatus%3Derror",
    )
  })

  it("prints the live directive pointer in the tab label", () => {
    const summary = { active_version_num: 4 } as unknown as Parameters<typeof agentTabLabel>[1]
    expect(agentTabLabel("directive", summary)).toBe("Directive v4")
    expect(agentTabLabel("directive", null)).toBe("Directive")
    expect(agentTabLabel("sessions", summary)).toBe("Sessions")
  })
})

describe("agent header", () => {
  it("carries the live identity and nothing the contract lacks", () => {
    const chips = agentHeaderChips(agent())
    expect(chips.map((chip) => chip.key)).toEqual(["slug", "id", "model", "tag:prod"])
    expect(chips[2]?.value).toBe("openai · gpt-4.1")
  })
})

describe("behavior figures", () => {
  it("uses live counters and the proposed 24-hour series", () => {
    const modelled = agent({ slug: "support-concierge" })
    const kpis = agentBehaviorKpis({
      agent: modelled,
      activity: proposedActivityFor(AGENT_ACTIVITY_FIXTURE, "support-concierge"),
      nowMs: Date.parse("2026-11-24T12:00:00.000Z"),
    })
    expect(kpis.map((kpi) => kpi.label)).toEqual([
      "Sessions, 24 h",
      "Error rate",
      "p95 latency",
      "Memories",
      "Tokens, all time",
      "Last active",
    ])
    expect(kpis[0]?.value).toBe("1,284")
    expect(kpis[3]?.value).toBe("7")
    expect(kpis[4]?.value).toBe("901,234")
    expect(kpis[5]?.value).toBe("1h ago")
  })

  it("does not borrow another agent's series", () => {
    const kpis = agentBehaviorKpis({ agent: agent(), activity: null, nowMs: 0 })
    expect(kpis[0]?.value).toBe("Not exposed")
    expect(kpis[0]?.helper).toContain("no series for this agent")
  })
})

describe("proposed contract labels", () => {
  it("states a mismatch only when the fixture names another agent", () => {
    expect(proposedAgentMismatch(AGENT_ACTIVITY_FIXTURE, "support-concierge")).toBeNull()
    expect(proposedAgentMismatch(AGENT_ACTIVITY_FIXTURE, "support-agent")).toContain("not a record of support-agent")
    expect(proposedDirectiveMismatch(AGENT_DIRECTIVE_FIXTURE, "support-agent")).toContain("labelled fixture")
    expect(proposedConfigurationMismatch(AGENT_CONFIGURATION_FIXTURE, "support-agent")).toContain("labelled fixture")
  })

  it("keeps the series and the axis derivable from the window", () => {
    expect(AGENT_ACTIVITY_FIXTURE.sessions).toHaveLength(96)
    expect(AGENT_ACTIVITY_FIXTURE.errors).toHaveLength(96)
    expect(bucketTimestamps(AGENT_ACTIVITY_FIXTURE.from, 15, 3)).toEqual([
      "2026-11-23T12:00:00.000Z",
      "2026-11-23T12:15:00.000Z",
      "2026-11-23T12:30:00.000Z",
    ])
    expect(positionPercent("2026-11-23T18:00:00Z", "2026-11-23T12:00:00Z", "2026-11-24T12:00:00Z")).toBe(25)
  })
})

describe("directive versions", () => {
  it("derives live, previous and retired from the append-only order", () => {
    const rows = directiveVersionRows(directiveDetail())
    expect(rows.map((row) => [row.versionLabel, row.state])).toEqual([
      ["v4", "live"],
      ["v3", "previous"],
      ["v2", "retired"],
    ])
    expect(rows[0]?.sessions).toBe(1042)
    expect(rows[0]?.changeNote).toBeNull()
    expect(rows[0]?.p95).toBeNull()
  })

  it("orders the live usage bars for the chart", () => {
    expect(directiveUsageBars(directiveDetail())).toEqual([
      { label: "v4", value: 1042 },
      { label: "v3", value: 242 },
    ])
  })

  it("marks the outcome causality as not exposed", () => {
    const compare = outcomeCompare(AGENT_ACTIVITY_FIXTURE)
    expect(compare.rows).toHaveLength(5)
    expect(compare.causality.source).toBe(OUTCOME_CAUSALITY_SOURCE)
    expect(compare.causality.reason).toContain("correlation only")
  })
})

describe("capture policy", () => {
  const state = {
    org_default: "metadata_only" as const,
    agent_overrides: {
      [AGENT]: "full_content" as const,
      "agt_billing_agent": "full_content" as const,
    },
    reveal_audited: true,
    pii_redacted: true,
  }

  it("prefers an id override, then a slug-derived seeded key, then the default", () => {
    expect(effectiveCaptureMode(state, agent()).effective).toBe("full_content")
    expect(effectiveCaptureMode(state, agent({ id: OTHER, slug: "billing-agent" })).effective).toBe("full_content")
    const fallback = effectiveCaptureMode(state, agent({ id: OTHER, slug: "other-agent" }))
    expect(fallback.effective).toBe("metadata_only")
    expect(fallback.overrideKey).toBeNull()
    expect(fallback.audited).toBe(true)
  })

  it("labels the two modes with the contract's own words", () => {
    expect(captureModeLabel("metadata_only")).toBe("metadata_only")
    expect(captureModeLabel("full_content")).toBe("full_content")
  })
})

describe("proposed agent fixtures", () => {
  it("parse against their zod schemas so drift fails here, not in a view", () => {
    expect(ProposedAgentActivitySchema.parse(AGENT_ACTIVITY_FIXTURE)).toEqual(AGENT_ACTIVITY_FIXTURE)
    expect(ProposedAgentDirectiveSchema.parse(AGENT_DIRECTIVE_FIXTURE)).toEqual(AGENT_DIRECTIVE_FIXTURE)
    expect(ProposedAgentConfigurationSchema.parse(AGENT_CONFIGURATION_FIXTURE)).toEqual(AGENT_CONFIGURATION_FIXTURE)
  })
})
