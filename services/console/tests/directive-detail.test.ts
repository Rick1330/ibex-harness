import { describe, expect, it } from "vitest"

import {
  DETAIL_RANGE_LABELS,
  DIRECTIVE_TABS,
  affectedAgents,
  diffPair,
  directiveStateBadge,
  directiveTabFromQuery,
  directiveTitle,
  directiveVerdict,
  effectiveSince,
  isDirectiveTab,
  latestVersionNum,
  neighbourIds,
  previousVersionNum,
  usageKpis,
  usageRows,
  versionHistoryRows,
} from "../app/lib/directive-detail"
import { OperatorDirectiveDetailSchema, OperatorDirectivePageSchema } from "../shared/operator/contracts"
import type { PublicOperatorDirectiveDetail } from "../shared/operator/public"

const AGENT = "22222222-2222-4222-8222-222222222222"
const DIRECTIVE = "11111111-1111-4111-8111-111111111111"

/**
 * A rollback: v3 exists and is newer, but the pointer names v2.
 */
const rolledBack = OperatorDirectiveDetailSchema.parse({
  id: DIRECTIVE,
  agent_id: AGENT,
  agent_name: "Support triage",
  agent_slug: "support-triage",
  is_active: true,
  injection_mode: "system_first",
  active_version_num: 2,
  version_count: 3,
  last_version_at: "2026-11-01T12:00:00.000Z",
  updated_at: "2026-11-02T12:00:00.000Z",
  versions: [
    {
      version_num: 3,
      content_digest: "sha256:abcdef012345",
      content_bytes: 2048,
      created_by: null,
      created_at: "2026-11-01T12:00:00.000Z",
      is_live: false,
    },
    {
      version_num: 2,
      content_digest: "sha256:fedcba543210",
      content_bytes: 1024,
      created_by: null,
      created_at: "2026-10-30T12:00:00.000Z",
      is_live: true,
    },
    {
      version_num: 1,
      content_digest: "sha256:0123456789ab",
      content_bytes: 512,
      created_by: null,
      created_at: "2026-10-02T08:00:00.000Z",
      is_live: false,
    },
  ],
  versions_truncated: false,
  usage: [
    { version_num: 3, sessions: 40, last_session_at: "2026-11-01T13:00:00.000Z" },
    { version_num: 2, sessions: 120, last_session_at: "2026-11-02T11:00:00.000Z" },
    { version_num: 1, sessions: 0, last_session_at: null },
  ],
  usage_truncated: false,
  usage_total_sessions: 160,
  usage_range: "7d",
  usage_window_start: "2026-10-26T12:00:00.000Z",
  observed_at: "2026-11-02T12:00:00.000Z",
  active_version_missing: false,
})

const empty = OperatorDirectiveDetailSchema.parse({
  ...rolledBack,
  active_version_num: null,
  versions: [],
  usage: [],
  usage_total_sessions: 0,
  version_count: 0,
  last_version_at: null,
  is_active: false,
})

describe("directive detail rows", () => {
  it("derives the timeline state from the pointer, not from position", () => {
    const rows = versionHistoryRows(rolledBack)
    expect(rows.map((row) => `${row.versionLabel}:${row.state}`)).toEqual([
      "v3:retired",
      "v2:live",
      "v1:previous",
    ])
    // The newest version is not live after a rollback.
    expect(latestVersionNum(rolledBack)).toBe(3)
    expect(previousVersionNum(rolledBack)).toBe(1)
    expect(rows[1]?.sizeLabel).toBe("1.0 KiB")
    expect(rows[1]?.digest).toBe("sha256:fedcba543210")
  })

  it("compares the pointer against its own predecessor, not the newest row", () => {
    expect(diffPair(rolledBack)).toEqual({ from: 1, to: 2 })
    expect(diffPair(empty)).toBeNull()
  })

  it("reports effective-since from the live version, not from updated_at", () => {
    expect(effectiveSince(rolledBack)).toBe("2026-10-30T12:00:00.000Z")
    expect(effectiveSince(empty)).toBeNull()
  })

  it("states the pointer in the verdict and the badge", () => {
    expect(directiveVerdict(rolledBack)).toBe("New sessions resolve to v2")
    expect(directiveVerdict(empty)).toBe(
      "This directive is inactive: a new session resolves to no version",
    )
    expect(directiveVerdict(null)).toBe("Directive unavailable")
    expect(directiveStateBadge(rolledBack)).toEqual({ label: "v2 live", tone: "ok" })
    expect(directiveStateBadge(empty)).toEqual({ label: "Inactive", tone: "neutral" })
    expect(
      directiveStateBadge({ ...rolledBack, is_active: true, active_version_num: null }),
    ).toEqual({ label: "No version published", tone: "warn" })
  })

  it("splits the usage window into exact rows with shares", () => {
    const rows = usageRows(rolledBack)
    expect(rows.map((row) => `${row.versionLabel}:${row.sessions}:${row.isCurrent}`)).toEqual([
      "v3:40:false",
      "v2:120:true",
      "v1:0:false",
    ])
    expect(rows[0]?.shareLabel).toBe("25.0%")
    expect(rows[2]?.shareLabel).toBe("0.0%")
    expect(rows[2]?.lastSessionLabel).toBe("Not recorded")
    expect(rows[2]?.lastSessionTitle).toBe("No session recorded")
  })

  it("keeps the off-pointer count honest after a rollback", () => {
    const kpis = usageKpis(rolledBack)
    expect(kpis.map((kpi) => `${kpi.label}=${kpi.value}`)).toEqual([
      "Sessions in range=160",
      "Busiest version=v2",
      "Off the live pointer=40",
      "Window starts=7d ago",
    ])
  })

  it("answers the agent panel with the one agent the contract binds", () => {
    expect(affectedAgents(rolledBack)).toEqual([
      { key: AGENT, id: AGENT, name: "Support triage", slug: "support-triage", sessionsLabel: "160 sessions" },
    ])
  })
})

describe("directive detail routing", () => {
  it("defaults to versions and accepts only declared tabs", () => {
    expect(DIRECTIVE_TABS.map((tab) => tab.id)).toEqual(["versions", "usage", "diff", "promotion", "audit"])
    expect(directiveTabFromQuery({ tab: "usage" })).toBe("usage")
    expect(directiveTabFromQuery({ tab: "nope" })).toBe("versions")
    expect(directiveTabFromQuery({})).toBe("versions")
    expect(isDirectiveTab("audit")).toBe(true)
    expect(isDirectiveTab("raw")).toBe(false)
    expect(DETAIL_RANGE_LABELS["24h"]).toBe("Last 24 h")
  })

  it("names the page by its agent once the record resolved", () => {
    expect(directiveTitle(null)).toBe("Directive")
    expect(directiveTitle(rolledBack)).toBe("Support triage · directive")
  })

  it("resolves neighbours only inside the page it read", () => {
    const page = OperatorDirectivePageSchema.parse({
      data: [
        summary("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "First"),
        summary("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "Second"),
        summary("cccccccc-cccc-4ccc-8ccc-cccccccccccc", "Third"),
      ],
      pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 3 },
      observed_at: "2026-11-30T12:00:00.000Z",
    })
    const neighbours = neighbourIds(page, "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
    expect(neighbours.inPage).toBe(true)
    expect(neighbours.previous?.agent_name).toBe("First")
    expect(neighbours.next?.agent_name).toBe("Third")
    expect(neighbourIds(page, DIRECTIVE)).toEqual({ previous: null, next: null, inPage: false })
    expect(neighbourIds(null, DIRECTIVE)).toEqual({ previous: null, next: null, inPage: false })
  })
})

function summary(id: string, name: string) {
  return {
    id,
    agent_id: AGENT,
    agent_name: name,
    agent_slug: name.toLowerCase(),
    is_active: true,
    injection_mode: "system_first" as const,
    active_version_num: 1,
    version_count: 1,
    last_version_at: "2026-11-01T12:00:00.000Z",
    updated_at: "2026-11-01T12:00:00.000Z",
  }
}

// Keep the imported type in use: the helpers above take the projected type.
const _narrow: PublicOperatorDirectiveDetail = rolledBack
void _narrow
