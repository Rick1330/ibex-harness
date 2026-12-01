import { describe, expect, it } from "vitest"

import { readPaletteQuery } from "../app/lib/search-query"
import {
  PALETTE_AGENT_LIMIT,
  paletteAgentKey,
  paletteAgentParams,
  paletteAgentRequest,
  paletteAgentUrl,
} from "../app/lib/search-read"

const request = (raw: string) => paletteAgentRequest(readPaletteQuery(raw))

describe("paletteAgentRequest", () => {
  it("issues no read without a clause the contract can express", () => {
    expect(request("")).toBeNull()
    expect(request("status:")).toBeNull()
    // A field the contract does not carry is a local predicate, not a read.
    expect(request("provider:openai")).toBeNull()
    expect(request("agent:support-concierge")).toBeNull()
  })

  it("sends free text as search and never as a filter value", () => {
    expect(request("order")).toEqual({ search: "order", status: null, tags: [] })
    expect(request("order status:active")).toEqual({ search: "order", status: "active", tags: [] })
    expect(request('"where is my order"')).toEqual({ search: "where is my order", status: null, tags: [] })
  })

  it("forwards one status and refuses a disjunction the contract cannot express", () => {
    expect(request("status:active")).toEqual({ search: null, status: "active", tags: [] })
    // No local filter over a first page dressed up as a search result.
    expect(request("status:(active OR paused)")).toBeNull()
    // A negated status cannot be expressed as one `status=` parameter.
    expect(request("-status:archived")).toBeNull()
  })

  it("forwards tags, including an OR group", () => {
    expect(request("tag:billing")).toEqual({ search: null, status: null, tags: ["billing"] })
    expect(request("tag:(billing OR support)")).toEqual({ search: null, status: null, tags: ["billing", "support"] })
  })

  it("drops a value the contract's own codec rejects instead of sending a 400", () => {
    expect(request("status:banana")).toBeNull()
    expect(request(`tag:${"x".repeat(80)}`)).toBeNull()
    // Rejecting one value does not discard an expressible one beside it.
    expect(request("order status:banana")).toEqual({ search: "order", status: null, tags: [] })
  })
})

describe("paletteAgentParams", () => {
  it("asks for the palette's page and the contract's own parameter names", () => {
    const params = paletteAgentParams({ search: "order", status: "active", tags: ["billing"] })
    expect(params.get("search")).toBe("order")
    expect(params.get("status")).toBe("active")
    expect(params.getAll("tags")).toEqual(["billing"])
    expect(params.get("limit")).toBe(String(PALETTE_AGENT_LIMIT))
    expect(params.has("cursor")).toBe(false)
  })

  it("omits an empty search and status rather than sending blanks", () => {
    const params = paletteAgentParams({ search: null, status: null, tags: [] })
    expect(params.has("search")).toBe(false)
    expect(params.has("status")).toBe(false)
    expect(params.toString()).toBe(`limit=${PALETTE_AGENT_LIMIT}`)
  })

  it("builds the one BFF route the Agents index uses", () => {
    expect(paletteAgentUrl({ search: "order", status: null, tags: [] })).toBe(
      `/api/operator/agents?limit=${PALETTE_AGENT_LIMIT}&search=order`,
    )
  })

  it("keys a request by its parameters, so a cosmetic clause reuses the read", () => {
    expect(paletteAgentKey({ search: "order", status: null, tags: [] })).toBe(
      paletteAgentKey({ search: "order", status: null, tags: [] }),
    )
    expect(paletteAgentKey({ search: "order", status: null, tags: [] })).not.toBe(
      paletteAgentKey({ search: "orders", status: null, tags: [] }),
    )
    expect(paletteAgentKey(null)).toBe("idle")
  })
})
