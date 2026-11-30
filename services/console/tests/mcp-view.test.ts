import { describe, expect, it } from "vitest"
import { MCP_TOOLS_FIXTURE, readLiveMcpToolsSurface, toolByName } from "../app/lib/mcp-content"
import {
  TOOL_APPROVAL_LABELS,
  TOOL_EFFECT_LABELS,
  TOOL_IDEMPOTENCY_LABELS,
  filterTools,
  toolErrorTone,
  toolRowViews,
} from "../app/lib/mcp-detail"

describe("tool inventory", () => {
  it("renders the board's five tools with their 24-hour figures", () => {
    const views = toolRowViews(MCP_TOOLS_FIXTURE.tools)
    expect(views.map((view) => view.name)).toEqual([
      "lookup_order",
      "reroute_parcel",
      "issue_refund",
      "lookup_plan",
      "create_checklist",
    ])
    expect(views.map((view) => view.server)).toEqual([
      "orders-mcp",
      "orders-mcp",
      "payments-mcp",
      "billing-mcp",
      "onboard-mcp",
    ])
    expect(views.map((view) => view.callsLabel)).toEqual(["1,022", "311", "244", "190", "142"])
    expect(views.map((view) => view.callersLabel)).toEqual(["3 agents", "2 agents", "1 agent", "1 agent", "1 agent"])
    expect(views.map((view) => view.errorLabel)).toEqual(["0.2%", "0.9%", "1.6%", "0%", "0%"])
  })

  it("states the catalogue total the fixture does not model", () => {
    expect(MCP_TOOLS_FIXTURE.tools).toHaveLength(5)
    expect(MCP_TOOLS_FIXTURE.catalogueTotal).toBe(18)
  })

  it("names a mutating tool as mutating", () => {
    const views = toolRowViews(MCP_TOOLS_FIXTURE.tools)
    expect(views.map((view) => view.effectLabel)).toEqual([
      "Read-only",
      "Mutating",
      "Mutating",
      "Read-only",
      "Mutating",
    ])
    expect(views[1]?.effectTone).toBe("warn")
    expect(TOOL_EFFECT_LABELS["read-only"]).toBe("Read-only")
  })
})

describe("tool contract", () => {
  it("carries the approval and idempotency a caller needs", () => {
    const refund = toolByName(MCP_TOOLS_FIXTURE, "issue_refund")
    expect(refund?.approval).toBe("step-up")
    expect(refund?.idempotency).toBe("keyed")
    expect(TOOL_APPROVAL_LABELS["step-up"]).toBe("Step-up required")
    expect(TOOL_IDEMPOTENCY_LABELS.keyed).toBe("Keyed")
    expect(refund?.params.some((param) => param.name === "idempotency_key" && param.required)).toBe(true)
  })

  it("bounds every tool and gives it a schema version", () => {
    for (const tool of MCP_TOOLS_FIXTURE.tools) {
      expect(tool.bounds.input.length).toBeGreaterThan(0)
      expect(tool.bounds.output.length).toBeGreaterThan(0)
      expect(tool.bounds.timeoutMs).toBeGreaterThan(0)
      expect(tool.schemaVersion).toMatch(/^v\d+$/)
    }
  })

  it("returns null for an unknown tool instead of an empty contract", () => {
    expect(toolByName(MCP_TOOLS_FIXTURE, "delete_everything")).toBeNull()
  })
})

describe("tool filtering", () => {
  it("matches name, purpose, server and scope", () => {
    expect(filterTools(MCP_TOOLS_FIXTURE.tools, { q: "refund", effects: [] })).toHaveLength(1)
    expect(filterTools(MCP_TOOLS_FIXTURE.tools, { q: "orders", effects: [] })).toHaveLength(2)
    expect(filterTools(MCP_TOOLS_FIXTURE.tools, { q: "payments:write", effects: [] })).toHaveLength(1)
    expect(filterTools(MCP_TOOLS_FIXTURE.tools, { q: "", effects: [] })).toHaveLength(5)
  })

  it("filters by side effect", () => {
    expect(filterTools(MCP_TOOLS_FIXTURE.tools, { q: "", effects: ["read-only"] })).toHaveLength(2)
    expect(filterTools(MCP_TOOLS_FIXTURE.tools, { q: "", effects: ["mutating"] })).toHaveLength(3)
  })
})

describe("tool error tone", () => {
  it("warns from one percent upward and keeps a zero neutral", () => {
    expect(toolErrorTone(0)).toBe("ok")
    expect(toolErrorTone(0.9)).toBe("ok")
    expect(toolErrorTone(1)).toBe("warn")
    expect(toolErrorTone(2.9)).toBe("warn")
  })
})

describe("tools live read", () => {
  it("fails closed because no route is served", async () => {
    await expect(readLiveMcpToolsSurface()).rejects.toThrow(/design-only/)
  })
})
