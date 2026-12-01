import { Bot } from "@lucide/vue"
import { primaryNavigation, type NavGroup } from "@/lib/navigation"
import type { PaletteRow } from "@/lib/search-model"
import type { OperatorAgent } from "~~/shared/operator/contracts"
import type { PublicOperatorAgentPage } from "~~/shared/operator/public"

/**
 * Rows for the two scopes the palette can actually search: the navigation
 * registry (`pages`) and `operator.agents.read.v1` (`agents`).
 *
 * Nothing here invents a row. A page row comes from `primaryNavigation` and an
 * agent row from a contract response; a field the contract does not carry stays
 * `null` and is written as "not recorded" rather than guessed.
 */

const NOT_RECORDED = "not recorded"

/** The palette's page scope is the core lifecycle, not the platform-tier previews. */
export function pageRows(groups: NavGroup[] = primaryNavigation): PaletteRow[] {
  return groups.flatMap((group) =>
    group.items.map((item) => ({
      id: `pages:${item.key}`,
      scope: "pages" as const,
      label: item.label,
      detail: `${group.label} · page`,
      to: item.to,
      icon: item.icon,
      recency: null,
      reference: item.key,
      status: null,
      provider: null,
      model: null,
      tags: [],
      group: group.label,
    })),
  )
}

/** The board's agent secondary line: `provider · model`. */
export function agentDetail(agent: OperatorAgent): string {
  return [agent.default_provider ?? `${NOT_RECORDED} (provider)`, agent.default_model ?? `${NOT_RECORDED} (model)`].join(
    " · ",
  )
}

/** Last activity is the ranking recency; the record's `updated_at` is the fallback. */
export function agentRecency(agent: OperatorAgent): string {
  return agent.last_active_at ?? agent.updated_at
}

export function agentRows(page: PublicOperatorAgentPage | null): PaletteRow[] {
  return (page?.data ?? []).map((agent) => ({
    id: `agents:${agent.id}`,
    scope: "agents" as const,
    label: agent.name,
    detail: agentDetail(agent),
    to: `/agents/${agent.id}`,
    icon: Bot,
    recency: agentRecency(agent),
    reference: agent.id,
    status: agent.status,
    provider: agent.default_provider,
    model: agent.default_model,
    tags: agent.tags,
    group: null,
  }))
}

/** Distinct, ordered values a query field can take, taken from the loaded rows. */
export function fieldValues(rows: PaletteRow[], field: keyof PaletteRow): string[] {
  const values = new Set<string>()
  for (const row of rows) {
    const value = row[field]
    if (typeof value === "string" && value.length > 0) values.add(value)
  }
  return [...values].sort()
}

/**
 * Every value the suggestion list may offer for a field, from pages and agents.
 *
 * `agent:` offers agent names only. The alias makes the field match a row's
 * label, and a page row's label is a page name, so taking labels from every row
 * would suggest `agent:Overview`.
 */
export function suggestionValues(rows: PaletteRow[]): Record<string, string[]> {
  const tags = [...new Set(rows.flatMap((row) => row.tags))].sort()
  const agents = rows.filter((row) => row.scope === "agents")
  return {
    status: fieldValues(rows, "status"),
    provider: fieldValues(rows, "provider"),
    model: fieldValues(rows, "model"),
    group: fieldValues(rows, "group"),
    agent: fieldValues(agents, "label"),
    tag: tags,
  }
}

export const RECENT_LIMIT = 5

/**
 * The palette's "Recent" group: rows opened from the palette in this tab.
 *
 * Kept in memory only. A search history is operator behaviour, and writing it to
 * storage would outlive the session for no product gain.
 */
export function rememberRecent(recents: PaletteRow[], row: PaletteRow): PaletteRow[] {
  return [row, ...recents.filter((entry) => entry.id !== row.id)].slice(0, RECENT_LIMIT)
}
