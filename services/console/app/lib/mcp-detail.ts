import type { McpTool, ToolApproval, ToolEffect, ToolIdempotency } from "@/lib/mcp-content"

/**
 * Presentation helpers for board 46.
 *
 * Pure: labels, tones and filtering. A tool's side effect and approval are printed
 * as words on every row and in the drawer, so no state is carried by colour alone.
 */

export const TOOL_EFFECT_LABELS: Record<ToolEffect, string> = {
  "read-only": "Read-only",
  mutating: "Mutating",
  external: "External",
}

export const TOOL_EFFECT_TONES: Record<ToolEffect, "neutral" | "warn" | "info"> = {
  "read-only": "neutral",
  mutating: "warn",
  external: "info",
}

export const TOOL_APPROVAL_LABELS: Record<ToolApproval, string> = {
  never: "Not required",
  "step-up": "Step-up required",
  policy: "Policy decides",
}

export const TOOL_IDEMPOTENCY_LABELS: Record<ToolIdempotency, string> = {
  yes: "Yes",
  keyed: "Keyed",
  no: "No",
}

export type ToolRowView = {
  name: string
  description: string
  server: string
  callsLabel: string
  callersLabel: string
  errorLabel: string
  effect: ToolEffect
  effectLabel: string
  effectTone: "neutral" | "warn" | "info"
  lastUsedLabel: string
}

export function toolRowView(tool: McpTool): ToolRowView {
  return {
    name: tool.name,
    description: tool.description,
    server: tool.server,
    callsLabel: tool.calls24h.toLocaleString("en-US"),
    callersLabel: `${tool.callers.length} ${tool.callers.length === 1 ? "agent" : "agents"}`,
    errorLabel: `${tool.errorRatePercent}%`,
    effect: tool.effect,
    effectLabel: TOOL_EFFECT_LABELS[tool.effect],
    effectTone: TOOL_EFFECT_TONES[tool.effect],
    lastUsedLabel: tool.lastUsedAt ?? "never called",
  }
}

export function toolRowViews(tools: McpTool[]): ToolRowView[] {
  return tools.map(toolRowView)
}

/** Free text over the tool name, its purpose, its server and its scope. */
export function filterTools(
  tools: McpTool[],
  options: { q: string; effects: ToolEffect[] },
): McpTool[] {
  const needle = options.q.trim().toLowerCase()
  return tools.filter((tool) => {
    if (options.effects.length > 0 && !options.effects.includes(tool.effect)) return false
    if (!needle) return true
    return `${tool.name} ${tool.description} ${tool.server} ${tool.scope}`.toLowerCase().includes(needle)
  })
}

/** Callout for an error rate a reader would want named rather than inferred. */
export function toolErrorTone(percent: number): "ok" | "warn" {
  return percent >= 1 ? "warn" : "ok"
}
