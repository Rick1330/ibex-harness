import { describe, expect, it } from "vitest"

import { GOVERN_NOW } from "../app/lib/govern-format"
import { auditDetail, parseAuditLogFixture, toAuditRow } from "../app/lib/audit-content"
import { auditEvents } from "../app/lib/audit-preview"
import {
  applyAuditClause,
  auditFacets,
  auditLogUnacceptableReason,
  auditLogViewQueryString,
  auditSavedViewLabel,
  auditTokens,
  filterAuditRows,
  groupAuditRows,
  parseAuditLogView,
  serializeAuditLogView,
  sortAuditRows,
  type AuditLogViewState,
} from "../app/lib/audit-view"

const log = parseAuditLogFixture()
const rows = log.entries
const NOW = GOVERN_NOW

describe("audit log codec", () => {
  it("defaults to every recorded event over seven days", () => {
    expect(parseAuditLogView({})).toEqual({
      q: "",
      actor: "",
      action: "",
      object: "",
      outcome: "all",
      range: "7d",
      view: "all",
    })
  })

  it("round-trips the board's five filters", () => {
    const state: AuditLogViewState = {
      q: "tombstone",
      actor: "Jon Park",
      action: "directive.*",
      object: "support",
      outcome: "rejected",
      range: "24h",
      view: "config",
    }
    expect(parseAuditLogView(Object.fromEntries(serializeAuditLogView(state)))).toEqual(state)
  })

  it("omits defaults from the URL", () => {
    expect(auditLogViewQueryString(parseAuditLogView({}))).toBe("")
  })

  it("refuses a state it cannot reproduce", () => {
    expect(auditLogUnacceptableReason({ origin: "console" })).toBe("unknown field “origin”")
    expect(auditLogUnacceptableReason({ range: "90d" })).toBe("unknown range “90d”")
    expect(auditLogUnacceptableReason({ view: "reveals" })).toBe("unknown saved view “reveals”")
    expect(() => parseAuditLogView({ range: "90d" }, true)).toThrow()
    expect(parseAuditLogView({ range: "90d" }).range).toBe("7d")
  })

  it("projects the URL into the query bar's tokens", () => {
    const tokens = auditTokens({ ...parseAuditLogView({}), actor: "maria", outcome: "rejected" })
    expect(tokens.map((token) => [token.field, token.value])).toEqual([
      ["actor", "maria"],
      ["outcome", "rejected"],
      ["range", "7d"],
    ])
  })

  it("applies one clause at a time", () => {
    const state = applyAuditClause(parseAuditLogView({}), "action", "memory.*")
    expect(state.action).toBe("memory.*")
    expect(applyAuditClause(state, "action", "")).toMatchObject({ action: "" })
    expect(applyAuditClause(state, "outcome", "not-an-outcome")).toBe(state)
  })
})

describe("audit rows through the proposed contract", () => {
  it("types every recorded event against the contract", () => {
    expect(log.total).toBe(auditEvents.length)
    expect(rows).toHaveLength(auditEvents.length)
  })

  it("derives the detail cell from the record's own fields", () => {
    const revoke = auditEvents.find((event) => event.action === "session.revoke")!
    expect(auditDetail(revoke)).toBe("reason: Lost laptop")
    const deny = auditEvents.find((event) => event.policy?.decision === "deny")!
    expect(auditDetail(deny)).toMatch(/^(allow|deny|require_approval) · /)
  })

  it("names the action's namespace for the badge", () => {
    const row = toAuditRow(auditEvents.find((event) => event.id === "evt_61a0c5")!)
    expect(row.action_namespace).toBe("memory")
    expect(row.event_href).toBe("/audit/events/evt_61a0c5")
    expect(row.redacted_fields).toEqual(["source_excerpt"])
  })

  it("applies actor, action, object and outcome filters", () => {
    expect(filterAuditRows(rows, { ...parseAuditLogView({}), actor: "Jon Park" }, NOW).length).toBeGreaterThan(0)
    expect(filterAuditRows(rows, { ...parseAuditLogView({}), action: "directive.*" }, NOW).every((row) => row.action.startsWith("directive."))).toBe(true)
    expect(filterAuditRows(rows, { ...parseAuditLogView({}), outcome: "rejected" }, NOW).every((row) => row.outcome === "rejected")).toBe(true)
    expect(filterAuditRows(rows, { ...parseAuditLogView({}), object: "mem_9ab3c2" }, NOW).map((row) => row.event_id)).toEqual([
      "evt_61a0c5",
    ])
  })

  it("applies the saved views the recorded set supports", () => {
    const config = filterAuditRows(rows, { ...parseAuditLogView({}), view: "config" }, NOW)
    expect(config.every((row) => ["directive.", "policy.", "agent."].some((prefix) => row.action.startsWith(prefix)))).toBe(true)
    expect(auditSavedViewLabel("config")).toBe("Configuration changes")
  })

  it("filters by the window and sorts newest first", () => {
    const day = filterAuditRows(rows, { ...parseAuditLogView({}), range: "1h" }, NOW)
    const week = filterAuditRows(rows, { ...parseAuditLogView({}), range: "7d" }, NOW)
    expect(day.length).toBeLessThanOrEqual(week.length)
    const sorted = sortAuditRows(week)
    expect(Date.parse(sorted[0]!.at)).toBeGreaterThanOrEqual(Date.parse(sorted.at(-1)!.at))
  })

  it("groups by UTC day", () => {
    const groups = groupAuditRows(sortAuditRows(rows))
    expect(groups.length).toBeGreaterThan(0)
    expect(groups[0]!.rows.every((row) => groupAuditRows([row])[0]!.label === groups[0]!.label)).toBe(true)
  })

  it("counts the facets over the rows in the window", () => {
    const inRange = filterAuditRows(rows, { ...parseAuditLogView({}), q: "" }, NOW)
    const facets = auditFacets(inRange, { ...parseAuditLogView({}), action: "memory" })
    expect(facets.map((facet) => facet.field)).toEqual(["action", "actor", "outcome"])
    expect(facets[0]?.values.find((value) => value.value === "memory")?.selected).toBe(true)
    expect(facets[0]?.values.reduce((sum, value) => sum + value.count, 0)).toBe(inRange.length)
  })
})
