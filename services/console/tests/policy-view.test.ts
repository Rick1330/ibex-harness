import { describe, expect, it } from "vitest"

import {
  buildPolicyFacets,
  clearPolicyToken,
  filterPolicyDefinitions,
  policyCatalogueRows,
  policyDefinitionFilter,
  policyDefinitionRows,
  policyDefinitionStats,
  policyQueryFromText,
  policyQueryTokens,
  policyResolutionOf,
  policyScopeBand,
} from "../app/lib/policy-view"
import {
  POLICY_DEFAULT_SNAPSHOT,
  defaultPolicyListStateV2,
  parsePolicyListQueryV2,
  serializePolicyListQueryV2,
} from "../app/lib/govern-query"
import { POLICY_CURRENT_SNAPSHOT, policyRulesForSnapshot } from "../app/lib/policy-preview"

describe("policy view", () => {
  it("derives one catalogue row per rule in the snapshot", () => {
    const rules = policyRulesForSnapshot(POLICY_DEFAULT_SNAPSHOT)
    const rows = policyDefinitionRows(POLICY_DEFAULT_SNAPSHOT)
    expect(rows).toHaveLength(rules.length)
    expect(rows.map((row) => row.id)).toEqual(rules.map((rule) => rule.id))
  })

  it("takes the version, state and change date from the rule revision", () => {
    const row = policyDefinitionRows(POLICY_DEFAULT_SNAPSHOT).find((entry) => entry.id === "tools.approval")
    expect(row).toBeDefined()
    expect(row!.version).toBe(`v${row!.revision.revision}`)
    expect(row!.state).toBe(row!.revision.mode === "enforced" ? "enforced" : "audit_only")
    expect(row!.changedAt).toBe(row!.revision.effectiveFrom)
  })

  it("derives the scope band from the agents a rule binds", () => {
    expect(policyScopeBand({ matches: [] })).toBe("org_default")
    expect(policyScopeBand({ matches: [{ agent: "a", runs: 1 }] })).toBe("per_agent")
    expect(
      policyScopeBand({
        matches: [
          { agent: "a", runs: 1 },
          { agent: "b", runs: 1 },
        ],
      }),
    ).toBe("org")
  })

  it("marks the capture rule overridden for a session with an agent override", () => {
    expect(
      policyResolutionOf({ area: "Content", matches: [{ agent: "Support triage · v14", runs: 1 }] }),
    ).toBe("overridden")
    expect(
      policyResolutionOf({ area: "Tools", matches: [{ agent: "Support triage · v14", runs: 1 }] }),
    ).toBe("in_force")
    expect(
      policyResolutionOf({ area: "Tools", matches: [{ agent: "Billing assistant · v9", runs: 1 }] }),
    ).toBe("not_bound")
  })

  it("never reports a runtime precedence it does not have", () => {
    for (const row of policyDefinitionRows(POLICY_DEFAULT_SNAPSHOT)) {
      expect(row.precedence).toBeNull()
    }
  })

  it("joins the board catalogue to the rule that carries each policy", () => {
    const rows = policyCatalogueRows()
    expect(rows.map((row) => row.label)).toEqual([
      "Capture policy",
      "Retention",
      "Memory write rules",
      "Tool allowlist",
      "Budget guard",
    ])
    for (const row of rows) {
      expect(row.version).toMatch(/^v\d+$/)
      expect(row.effectiveFor.length).toBeGreaterThan(0)
    }
  })

  it("defaults the catalogue to the current snapshot and derives its state from that revision", () => {
    expect(policyCatalogueRows()).toEqual(policyCatalogueRows(POLICY_CURRENT_SNAPSHOT))
    const rows = policyCatalogueRows()
    expect(rows.find((row) => row.id === "catalogue.tools")?.version).toBe("v5")
    expect(rows.find((row) => row.id === "catalogue.capture")?.state).toBe("audit only")
  })

  it("reads the catalogue version, effective date and state from a superseded snapshot", () => {
    const current = policyCatalogueRows()
    const superseded = policyCatalogueRows("pol_2026_10_24_01")
    const currentTools = current.find((row) => row.id === "catalogue.tools")
    const supersededTools = superseded.find((row) => row.id === "catalogue.tools")
    expect(currentTools?.version).toBe("v5")
    expect(supersededTools?.version).toBe("v4")
    expect(supersededTools?.changedAt).toBe("2026-10-24T03:00:00Z")
    expect(supersededTools?.state).toBe("enforced")
    expect(superseded.find((row) => row.id === "catalogue.budget")?.version).toBe("v3")
    expect(superseded.find((row) => row.id === "catalogue.capture")?.state).toBe("audit only")
  })

  it("filters by query, effect, state and area", () => {
    const rows = policyDefinitionRows(POLICY_DEFAULT_SNAPSHOT)
    const base = policyDefinitionFilter(defaultPolicyListStateV2())
    expect(filterPolicyDefinitions(rows, base)).toHaveLength(rows.length)
    expect(filterPolicyDefinitions(rows, { ...base, area: "Tools" }).every((row) => row.area === "Tools")).toBe(true)
    expect(filterPolicyDefinitions(rows, { ...base, mode: "advisory" }).every((row) => row.state === "audit_only")).toBe(true)
    expect(filterPolicyDefinitions(rows, { ...base, q: "refund" }).map((row) => row.id)).toEqual(["tools.approval"])
  })

  it("counts facets against the rows the other facets admit", () => {
    const rows = policyDefinitionRows(POLICY_DEFAULT_SNAPSHOT)
    const facets = buildPolicyFacets(rows, policyDefinitionFilter(defaultPolicyListStateV2()))
    expect(facets.map((facet) => facet.field)).toEqual(["effect", "mode", "area"])
    const area = facets.find((facet) => facet.field === "area")
    expect(area?.values.reduce((sum, value) => sum + value.count, 0)).toBe(rows.length)
  })

  it("summarises the counters without inventing a row", () => {
    const rows = policyDefinitionRows(POLICY_DEFAULT_SNAPSHOT)
    const stats = policyDefinitionStats(rows)
    expect(stats.policies).toBe(rows.length)
    expect(stats.enforced + stats.auditOnly).toBe(rows.length)
    expect(stats.agentsBound).toBeGreaterThan(0)
  })

  it("round-trips the query tokens through the URL codec", () => {
    const state = parsePolicyListQueryV2({ effect: "deny", mode: "advisory", area: "Spend", changed: "1", q: "budget" })
    const tokens = policyQueryTokens(state)
    expect(tokens.map((token) => token.field)).toEqual(["text", "effect", "mode", "area", "changed"])
    for (let index = tokens.length - 1; index >= 0; index -= 1) {
      const cleared = clearPolicyToken(state, index)
      expect(cleared).not.toBe(state)
    }
    expect(parsePolicyListQueryV2(Object.fromEntries(serializePolicyListQueryV2(state)))).toEqual(state)
  })

  it("accepts only known field values from the query bar", () => {
    const base = defaultPolicyListStateV2()
    expect(policyQueryFromText(base, "effect:deny").effect).toBe("deny")
    expect(policyQueryFromText(base, "effect:bogus").effect).toBe("all")
    expect(policyQueryFromText(base, "area:Spend").area).toBe("Spend")
    expect(policyQueryFromText(base, "free text").q).toBe("free text")
    expect(policyQueryFromText(base, "changed:snapshot").changed).toBe(true)
  })
})
