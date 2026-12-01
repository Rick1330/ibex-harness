import { useSurfaceData, type SurfaceData } from "@/lib/surface-data"

/**
 * The MCP tools surface, board 46.
 *
 * `operator.mcp.tools.v1` is the intended contract and `shared/operator/surfaces.ts`
 * records `/mcp-tools` as a platform-tier preview with no served route. Nothing is
 * invoked from this console and no live catalogue is claimed.
 *
 * The board's row is the tool inventory: name, one-line purpose, server, 24-hour
 * calls, who may call it and its error rate. A tool's schema, approval rule,
 * idempotency and bounds are the per-tool detail the board has no column for; they
 * live in the read-only drawer and carry a "Proposed contract" chip.
 */

export const MCP_TOOLS_SURFACE_KEY = "mcp-tools" as const
export const MCP_TOOLS_CONTRACT = "operator.mcp.tools.v1"

export type ToolEffect = "read-only" | "mutating" | "external"
export type ToolApproval = "never" | "step-up" | "policy"
export type ToolIdempotency = "yes" | "keyed" | "no"

export type McpToolParam = {
  name: string
  type: string
  required: boolean
  note?: string
}

export type McpTool = {
  name: string
  description: string
  server: string
  /** The server-side scope the tool's handler runs under. */
  scope: string
  effect: ToolEffect
  approval: ToolApproval
  idempotency: ToolIdempotency
  calls24h: number
  /** Callers, spelled out so "3 agents" is not a bare number. */
  callers: string[]
  errorRatePercent: number
  lastUsedAt: string | null
  params: McpToolParam[]
  bounds: { input: string; output: string; timeoutMs: number }
  schemaVersion: string
}

export type McpToolsSurface = {
  tools: McpTool[]
  /** Tools the catalogue would hold; the fixture models five of them. */
  catalogueTotal: number
  observedAt: string
}

export const MCP_TOOLS_FIXTURE: McpToolsSurface = {
  tools: [
    {
      name: "lookup_order",
      description: "Look up an order by number",
      server: "orders-mcp",
      scope: "orders:read",
      effect: "read-only",
      approval: "never",
      idempotency: "yes",
      calls24h: 1022,
      callers: ["Support Concierge", "Order Triage", "Refund Reviewer"],
      errorRatePercent: 0.2,
      lastUsedAt: "2026-11-02T08:58:12Z",
      params: [
        { name: "order_number", type: "string", required: true, note: "format ORD-000000" },
        { name: "include_items", type: "boolean", required: false },
      ],
      bounds: { input: "4 KB", output: "64 KB", timeoutMs: 2000 },
      schemaVersion: "v3",
    },
    {
      name: "reroute_parcel",
      description: "Change delivery address",
      server: "orders-mcp",
      scope: "orders:write",
      effect: "mutating",
      approval: "policy",
      idempotency: "keyed",
      calls24h: 311,
      callers: ["Order Triage", "Support Concierge"],
      errorRatePercent: 0.9,
      lastUsedAt: "2026-11-02T08:41:07Z",
      params: [
        { name: "order_number", type: "string", required: true },
        { name: "address", type: "object", required: true, note: "validated against the carrier schema" },
        { name: "idempotency_key", type: "string", required: true },
      ],
      bounds: { input: "8 KB", output: "4 KB", timeoutMs: 5000 },
      schemaVersion: "v2",
    },
    {
      name: "issue_refund",
      description: "Refund to original payment",
      server: "payments-mcp",
      scope: "payments:write",
      effect: "mutating",
      approval: "step-up",
      idempotency: "keyed",
      calls24h: 244,
      callers: ["Refund Reviewer"],
      errorRatePercent: 1.6,
      lastUsedAt: "2026-11-02T08:33:55Z",
      params: [
        { name: "payment_id", type: "string", required: true },
        { name: "amount_cents", type: "integer", required: true, note: "bounded by the original charge" },
        { name: "reason", type: "string", required: true },
        { name: "idempotency_key", type: "string", required: true },
      ],
      bounds: { input: "8 KB", output: "4 KB", timeoutMs: 8000 },
      schemaVersion: "v5",
    },
    {
      name: "lookup_plan",
      description: "Read a billing plan",
      server: "billing-mcp",
      scope: "billing:read",
      effect: "read-only",
      approval: "never",
      idempotency: "yes",
      calls24h: 190,
      callers: ["Billing Helper"],
      errorRatePercent: 0,
      lastUsedAt: "2026-11-02T08:12:40Z",
      params: [{ name: "plan_id", type: "string", required: true }],
      bounds: { input: "2 KB", output: "16 KB", timeoutMs: 2000 },
      schemaVersion: "v1",
    },
    {
      name: "create_checklist",
      description: "Create onboarding tasks",
      server: "onboard-mcp",
      scope: "onboarding:write",
      effect: "mutating",
      approval: "never",
      idempotency: "keyed",
      calls24h: 142,
      callers: ["Onboarding Guide"],
      errorRatePercent: 0,
      lastUsedAt: "2026-11-02T07:58:03Z",
      params: [
        { name: "account_id", type: "string", required: true },
        { name: "template", type: "string", required: true, note: "an allowlisted template id" },
      ],
      bounds: { input: "8 KB", output: "8 KB", timeoutMs: 5000 },
      schemaVersion: "v2",
    },
  ],
  catalogueTotal: 18,
  observedAt: "2026-11-02T09:00:00Z",
}

/**
 * The read a served route would perform. No route is served, so it throws; the
 * seam never calls it while the registry says `preview`.
 */
export async function readLiveMcpToolsSurface(): Promise<McpToolsSurface> {
  throw new Error(`${MCP_TOOLS_CONTRACT} is design-only: no operator route is served for the tool inventory.`)
}

export function useMcpToolsSurface(): SurfaceData<McpToolsSurface> {
  return useSurfaceData<McpToolsSurface>({
    surfaceKey: MCP_TOOLS_SURFACE_KEY,
    readLive: readLiveMcpToolsSurface,
    fixture: MCP_TOOLS_FIXTURE,
  })
}

export function toolByName(surface: McpToolsSurface, name: string): McpTool | null {
  return surface.tools.find((tool) => tool.name === name) ?? null
}
