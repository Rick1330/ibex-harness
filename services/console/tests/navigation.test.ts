import { describe, expect, it } from "vitest"

import { breadcrumbFor, humaniseSegment } from "../app/lib/navigation"

/**
 * The header breadcrumb (design spec §4: `Group › Page › Object`).
 *
 * The reported defect was that nested routes printed the URL segment where a
 * label belongs (`timeline`, `deliveries`, `erasure`) and printed a page segment
 * in the record position. These cases pin the three positions: the page label
 * comes from the surface or from a section beneath it, the record is the id, and
 * a trailing segment under a record is the tab's label.
 */
describe("breadcrumb page and object", () => {
  it("keeps the frozen top-level labels", () => {
    expect(breadcrumbFor("/")).toEqual({
      group: "Lifecycle",
      parent: null,
      label: "Overview",
      object: null,
      objectIsId: true,
      tab: null,
    })
    expect(breadcrumbFor("/sessions").label).toBe("Sessions")
    expect(breadcrumbFor("/sessions/").label).toBe("Sessions")
    expect(breadcrumbFor("/memories").label).toBe("Memories")
    expect(breadcrumbFor("/evidence").label).toBe("Evidence")
    expect(breadcrumbFor("/agents").label).toBe("Agents")
    expect(breadcrumbFor("/coverage")).toEqual({
      group: "Operate",
      parent: null,
      label: "Data coverage",
      object: null,
      objectIsId: true,
      tab: null,
    })
  })

  it("names a record route's group, page and id", () => {
    const crumb = breadcrumbFor("/sessions/7c3f9e21-0000-4000-8000-000000000001")
    expect(crumb.group).toBe("Lifecycle")
    expect(crumb.label).toBe("Sessions")
    expect(crumb.object).toBe("7c3f9e21-0000-4000-8000-000000000001")
    expect(crumb.objectIsId).toBe(true)
    expect(crumb.tab).toBeNull()
  })

  it("labels a tab instead of printing its segment", () => {
    expect(breadcrumbFor("/sessions/abc/timeline").tab).toBe("Timeline")
    expect(breadcrumbFor("/sessions/abc/memories").tab).toBe("Memories")
    expect(breadcrumbFor("/sessions/abc/evidence").tab).toBe("Evidence")
    expect(breadcrumbFor("/sessions/abc/raw").tab).toBe("Raw")
    expect(breadcrumbFor("/memories/m1/history").tab).toBe("History")
    expect(breadcrumbFor("/memories/m1/retrievals").tab).toBe("Retrievals")
    expect(breadcrumbFor("/memories/m1/lineage").tab).toBe("Lineage")
    expect(breadcrumbFor("/memories/m1/evidence").tab).toBe("Evidence")
    expect(breadcrumbFor("/agents/support-concierge/sessions").tab).toBe("Sessions")
    expect(breadcrumbFor("/agents/support-concierge/memories").tab).toBe("Memories")
    expect(breadcrumbFor("/agents/support-concierge/directive").tab).toBe("Directive")
    expect(breadcrumbFor("/agents/support-concierge/configuration").tab).toBe("Configuration")
  })

  it("keeps the surface above a page-level child route", () => {
    // Board 35: `Lifecycle › Evidence › Deliveries`. The child page is added
    // *under* the surface; replacing the surface with it dropped the level that
    // says where the page belongs.
    expect(breadcrumbFor("/evidence/deliveries")).toEqual({
      group: "Lifecycle",
      parent: "Evidence",
      label: "Deliveries",
      object: null,
      objectIsId: true,
      tab: null,
    })
    expect(breadcrumbFor("/evidence/audit").parent).toBe("Evidence")
    expect(breadcrumbFor("/evidence/audit").label).toBe("Audit log")
    expect(breadcrumbFor("/audit/integrity").parent).toBe("Audit log")
    expect(breadcrumbFor("/audit/integrity").label).toBe("Integrity")
    expect(breadcrumbFor("/drift/baselines").parent).toBe("Drift")
    expect(breadcrumbFor("/drift/baselines").label).toBe("Baselines")
    expect(breadcrumbFor("/policies/compare").parent).toBe("Policies")
    expect(breadcrumbFor("/policies/compare").label).toBe("Compare snapshots")
  })

  it("keeps a surface crumb parentless", () => {
    // A surface is the top of its own path: a `parent` there would print the
    // surface twice.
    expect(breadcrumbFor("/evidence").parent).toBeNull()
    expect(breadcrumbFor("/sessions").parent).toBeNull()
    expect(breadcrumbFor("/").parent).toBeNull()
  })

  it("keeps the record under a page-level child route", () => {
    // Board 36: `Lifecycle › Evidence › Erasure › 7a31…`.
    const erasure = breadcrumbFor("/evidence/erasure/7a31c0de")
    expect(erasure.group).toBe("Lifecycle")
    expect(erasure.parent).toBe("Evidence")
    expect(erasure.label).toBe("Erasure")
    expect(erasure.object).toBe("7a31c0de")
    expect(erasure.objectIsId).toBe(true)
    expect(erasure.tab).toBeNull()

    const rule = breadcrumbFor("/policies/rules/pol_rule_1")
    expect(rule.label).toBe("Rules")
    expect(rule.object).toBe("pol_rule_1")

    // A two-part record keeps the identifier a reader can search for.
    expect(breadcrumbFor("/audit/objects/agent/agt_1").object).toBe("agt_1")
    expect(breadcrumbFor("/drift/baselines/support-concierge").object).toBe("support-concierge")
  })

  it("names the explore record routes", () => {
    const trace = breadcrumbFor("/explore/t/c41d09aa")
    expect(trace.group).toBe("Investigate")
    expect(trace.label).toBe("Trace runs")
    expect(trace.object).toBe("c41d09aa")

    const run = breadcrumbFor("/explore/r/72d1371c")
    expect(run.label).toBe("Run detail")
    expect(run.object).toBe("72d1371c")
  })
})

describe("breadcrumb degradation", () => {
  it("humanises an unknown tab segment instead of dropping or blanking it", () => {
    const crumb = breadcrumbFor("/sessions/abc/unknown-tab")
    expect(crumb.tab).toBe("Unknown tab")
    expect(crumb.object).toBe("abc")
  })

  it("humanises the unknown segment at every position it can appear", () => {
    expect(humaniseSegment("unknown-tab")).toBe("Unknown tab")
    expect(humaniseSegment("a_b")).toBe("A b")
    expect(humaniseSegment("seg")).toBe("Seg")
    // Never an empty crumb, even for a segment that is only separators.
    expect(humaniseSegment("--")).toBe("--")
  })

  it("keeps the workspace fallback for a path no surface claims", () => {
    expect(breadcrumbFor("/not-a-surface")).toEqual({
      group: "Workspace",
      parent: null,
      label: "Console",
      object: null,
      objectIsId: true,
      tab: null,
    })
  })

  it("survives a malformed percent-escape", () => {
    expect(breadcrumbFor("/sessions/%E0%A4%A").object).toBe("%E0%A4%A")
  })

  it("decodes an encoded identifier", () => {
    expect(breadcrumbFor("/agents/support%20concierge").object).toBe("support concierge")
  })
})
