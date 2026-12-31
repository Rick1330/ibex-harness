import {
  POLICY_AREA_ORDER,
  POLICY_CURRENT_SNAPSHOT,
  POLICY_EFFECT_FILTER_LABELS,
  POLICY_MODE_FILTER_LABELS,
  policyCatalogue,
  policyChanged,
  policyFiredDelta,
  policyRulesForSnapshot,
  policySessionSnapshot,
  type PolicyArea,
  type PolicyCatalogueEntry,
  type PolicyEffect,
  type PolicyEffectFilter,
  type PolicyModeFilter,
  type PolicyRuleRevision,
  type PolicyRuleView,
} from "./policy-preview"
import type { PolicyListStateV2, PolicyRuleSort } from "./govern-query"

/**
 * Presentation model for the Policies index (board 33).
 *
 * The board's list is a policy catalogue, while the fixture layer holds the
 * individual rules. This module derives the board's columns from the rule fixture
 * so the two never disagree, and it derives the things the fixture actually
 * determines:
 *
 * - **scope band** from the agents a rule binds (0 → org default, 1 → per agent,
 *   >1 → org). It is a derivation, not a runtime claim, and the column label says so.
 * - **resolution** from the inspected session in `policySessionSnapshot` (the
 *   session the preview panel names). A rule that binds that session is in force;
 *   the capture rule is overridden by the session's agent override; a rule that
 *   does not bind the session is not bound.
 * - **precedence** is `null` on purpose: runtime ordering belongs to the policy
 *   engine and is not part of the fixture. The page renders it as not reported.
 *
 * Everything here is pure; the page owns the URL (`govern-query`) and the
 * component owns the markup.
 */

export type PolicyScopeBand = "org_default" | "org" | "per_agent"

export const POLICY_SCOPE_LABELS: Record<PolicyScopeBand, string> = {
  org_default: "Org default",
  org: "Org",
  per_agent: "Per agent",
}

export type PolicyResolution = "in_force" | "overridden" | "not_bound"

export const POLICY_RESOLUTION_LABELS: Record<PolicyResolution, string> = {
  in_force: "In force",
  overridden: "Overridden",
  not_bound: "Not bound",
}

export const POLICY_SESSION_AGENT = "Support triage · v14"

/** The board's one-line descriptions, keyed by rule id. */
const POLICY_DESCRIPTIONS: Record<string, string> = {
  "content.pii": "What content is stored and who can reveal it.",
  "data.retention": "How long runs, memories and content are kept.",
  "context.injection": "Allowed categories, confidence floor, dedup threshold.",
  "tools.approval": "Which tools an agent may call.",
  "models.allowlist": "Which providers and models are approved.",
  "budget.ceiling": "Spend and token limits per agent.",
}

const AREA_FALLBACK = "Policy rules for this area."

export type PolicyDefinitionRow = {
  id: string
  label: string
  summary: string
  description: string
  area: PolicyArea
  revision: PolicyRuleRevision
  scopeBand: PolicyScopeBand
  version: string
  agentsBound: number
  changedAt: string
  changedBy: string
  state: "enforced" | "audit_only"
  effect: PolicyEffect
  resolution: PolicyResolution
  effectiveFor: string[]
  changed: boolean
  /** Decision join for the sampled window; `null` means no decision data joined. */
  fired: number | null
  firedDelta: string
  /** Runtime ordering is owned by the engine and is not reported by the fixture. */
  precedence: number | null
}

export function policyScopeBand(row: Pick<PolicyRuleView, "matches">): PolicyScopeBand {
  if (row.matches.length === 0) return "org_default"
  if (row.matches.length === 1) return "per_agent"
  return "org"
}

export function policyResolutionOf(
  row: Pick<PolicyRuleView, "area" | "matches">,
  session: { agent: string; captureOverridden: boolean } = {
    agent: POLICY_SESSION_AGENT,
    captureOverridden: policySessionSnapshot.capture.overridden,
  },
): PolicyResolution {
  if (row.area === "Content" && session.captureOverridden) return "overridden"
  return row.matches.some((match) => match.agent === session.agent) ? "in_force" : "not_bound"
}

export function policyDefinitionRow(rule: PolicyRuleView): PolicyDefinitionRow {
  return {
    id: rule.id,
    label: rule.label,
    summary: rule.revision.summary,
    description: POLICY_DESCRIPTIONS[rule.id] ?? AREA_FALLBACK,
    area: rule.area,
    revision: rule.revision,
    scopeBand: policyScopeBand(rule),
    version: `v${rule.revision.revision}`,
    agentsBound: rule.matches.length,
    changedAt: rule.revision.effectiveFrom,
    changedBy: rule.revision.changedBy,
    state: rule.revision.mode === "enforced" ? "enforced" : "audit_only",
    effect: rule.revision.effect,
    resolution: policyResolutionOf(rule),
    effectiveFor: rule.matches.map((match) => match.agent),
    changed: policyChanged(rule),
    fired: rule.fired,
    firedDelta: policyFiredDelta(rule).label,
    precedence: null,
  }
}

/** Board 33 rows for the snapshot the page is reading. */
export function policyDefinitionRows(snapshotId: string): PolicyDefinitionRow[] {
  return policyRulesForSnapshot(snapshotId).map(policyDefinitionRow)
}

export type PolicyCatalogueRow = PolicyCatalogueEntry & {
  resolution: PolicyResolution
  /** Runtime ordering is owned by the engine and is not reported by the fixture. */
  precedence: number | null
  changed: boolean
}

/**
 * The board's catalogue joined to the rule revision in force for the selected
 * snapshot. Defaults to the current snapshot, so callers/tests that omit the
 * argument read the same view as the page. Resolution, effective date, version
 * and state are derived from that snapshot's rule view, so a catalogue row
 * cannot claim a value the selected snapshot does not carry.
 */
function catalogueState(mode: string | undefined, fallback: PolicyCatalogueRow["state"]): PolicyCatalogueRow["state"] {
  if (mode === undefined) return fallback
  return mode === "enforced" ? "enforced" : "audit only"
}

export function policyCatalogueRows(snapshotId: string = POLICY_CURRENT_SNAPSHOT): PolicyCatalogueRow[] {
  const rules = new Map(policyRulesForSnapshot(snapshotId).map((rule) => [rule.id, rule]))
  return policyCatalogue.map((entry) => {
    const rule = rules.get(entry.ruleId)
    const revision = rule?.revision ?? null
    return {
      ...entry,
      resolution: rule ? policyResolutionOf(rule) : "not_bound",
      precedence: null,
      changed: rule ? policyChanged(rule) : false,
      effectiveFor: rule ? rule.matches.map((match) => match.agent) : entry.effectiveFor,
      version: revision ? `v${revision.revision}` : entry.version,
      state: catalogueState(revision?.mode, entry.state),
      changedAt: revision ? revision.effectiveFrom : entry.changedAt,
    }
  })
}

export type PolicyDefinitionFilter = {
  q: string
  effect: PolicyEffectFilter
  mode: PolicyModeFilter
  area: PolicyArea | "all"
  changed: boolean
}

export function filterPolicyDefinitions(
  rows: PolicyDefinitionRow[],
  filter: PolicyDefinitionFilter,
): PolicyDefinitionRow[] {
  const query = filter.q.trim().toLowerCase()
  return rows.filter((row) => {
    if (filter.changed && !row.changed) return false
    if (filter.effect !== "all" && row.effect !== filter.effect) return false
    if (filter.mode !== "all" && row.state !== filter.mode) return false
    if (filter.area !== "all" && row.area !== filter.area) return false
    if (!query) return true
    return [row.id, row.label, row.description, row.summary, row.area, row.revision.condition].some((value) =>
      value.toLowerCase().includes(query),
    )
  })
}

export function sortPolicyDefinitions(rows: PolicyDefinitionRow[], sort: PolicyRuleSort): PolicyDefinitionRow[] {
  return [...rows].sort((left, right) => (sort === "name" ? left.label.localeCompare(right.label) : 0))
}

export type PolicyFacetValue = {
  value: string
  label: string
  count: number
  selected?: boolean
}

export type PolicyFacet = {
  field: string
  label: string
  values: PolicyFacetValue[]
  bars?: boolean
}

function matchesWithout(
  rows: PolicyDefinitionRow[],
  filter: PolicyDefinitionFilter,
  field: "effect" | "mode" | "area",
): PolicyDefinitionRow[] {
  return rows.filter((row) => {
    if (filter.changed && !row.changed) return false
    if (field !== "effect" && filter.effect !== "all" && row.effect !== filter.effect) return false
    if (field !== "mode" && filter.mode !== "all" && row.state !== filter.mode) return false
    if (field !== "area" && filter.area !== "all" && row.area !== filter.area) return false
    return true
  })
}

/**
 * Per-field value lists with counts. Counts use the rows that the other facets
 * still admit, so a value's count is the result of adding it, not a stale total.
 */
export function buildPolicyFacets(rows: PolicyDefinitionRow[], filter: PolicyDefinitionFilter): PolicyFacet[] {
  const effectRows = matchesWithout(rows, filter, "effect")
  const modeRows = matchesWithout(rows, filter, "mode")
  const areaRows = matchesWithout(rows, filter, "area")

  const effectValues = (Object.entries(POLICY_EFFECT_FILTER_LABELS) as [PolicyEffectFilter, string][])
    .filter(([value]) => value !== "all")
    .map(([value, label]) => ({
      value,
      label,
      count: effectRows.filter((row) => row.effect === value).length,
      selected: filter.effect === value,
    }))
    .filter((entry) => entry.count > 0 || entry.selected)

  const modeValues = (Object.entries(POLICY_MODE_FILTER_LABELS) as [PolicyModeFilter, string][])
    .filter(([value]) => value !== "all")
    .map(([value, label]) => ({
      value,
      label,
      count: modeRows.filter((row) => row.state === value).length,
      selected: filter.mode === value,
    }))
    .filter((entry) => entry.count > 0 || entry.selected)

  const areaValues = POLICY_AREA_ORDER.map((area) => ({
    value: area,
    label: area,
    count: areaRows.filter((row) => row.area === area).length,
    selected: filter.area === area,
  })).filter((entry) => entry.count > 0 || entry.selected)

  return [
    { field: "effect", label: "Effect", values: effectValues, bars: true },
    { field: "mode", label: "State", values: modeValues, bars: true },
    { field: "area", label: "Area", values: areaValues, bars: true },
  ]
}

export type PolicyDefinitionStats = {
  policies: number
  enforced: number
  auditOnly: number
  agentsBound: number
  changed: number
  inForce: number
}

export function policyDefinitionStats(rows: PolicyDefinitionRow[]): PolicyDefinitionStats {
  const agents = new Set<string>()
  for (const row of rows) for (const agent of row.effectiveFor) agents.add(agent)
  return {
    policies: rows.length,
    enforced: rows.filter((row) => row.state === "enforced").length,
    auditOnly: rows.filter((row) => row.state === "audit_only").length,
    agentsBound: agents.size,
    changed: rows.filter((row) => row.changed).length,
    inForce: rows.filter((row) => row.resolution === "in_force").length,
  }
}

/** The filter the board's controls read, from the URL state. */
export function policyDefinitionFilter(state: PolicyListStateV2): PolicyDefinitionFilter {
  return { q: state.q, effect: state.effect, mode: state.mode, area: state.area, changed: state.changed }
}

export type PolicyQueryToken = {
  field: string
  value: string
  negated: boolean
  kind: "text" | "filter" | "has" | "compare"
}

/**
 * The query bar's token view, derived from the same URL state the facets edit.
 * The bar renders parse output; this module is that parse step for the policy
 * fields, so the bar never invents a token.
 */
export function policyQueryTokens(state: PolicyListStateV2): PolicyQueryToken[] {
  const tokens: PolicyQueryToken[] = []
  if (state.q.trim()) tokens.push({ field: "text", value: state.q.trim(), negated: false, kind: "text" })
  if (state.effect !== "all") tokens.push({ field: "effect", value: state.effect, negated: false, kind: "filter" })
  if (state.mode !== "all") tokens.push({ field: "mode", value: state.mode, negated: false, kind: "filter" })
  if (state.area !== "all") tokens.push({ field: "area", value: state.area, negated: false, kind: "filter" })
  if (state.changed) tokens.push({ field: "changed", value: "snapshot", negated: false, kind: "has" })
  return tokens
}

const EFFECT_VALUES = Object.keys(POLICY_EFFECT_FILTER_LABELS).filter((value) => value !== "all") as PolicyEffectFilter[]
const MODE_VALUES = Object.keys(POLICY_MODE_FILTER_LABELS).filter((value) => value !== "all") as PolicyModeFilter[]

/**
 * Apply one query-bar submission. A recognised `field:value` sets that field;
 * anything else becomes free text. Values are validated against the same
 * vocabularies the codec accepts, so the URL never carries an unknown filter.
 */
export function policyQueryFromText(state: PolicyListStateV2, text: string): PolicyListStateV2 {
  const trimmed = text.trim()
  const match = /^(effect|mode|area|changed):(.+)$/i.exec(trimmed)
  if (!match) return { ...state, q: trimmed.slice(0, 120) }
  const field = match[1]!.toLowerCase()
  const value = match[2]!.trim()
  if (field === "effect" && (EFFECT_VALUES as string[]).includes(value)) {
    return { ...state, effect: value as PolicyEffectFilter }
  }
  if (field === "mode" && (MODE_VALUES as string[]).includes(value)) {
    return { ...state, mode: value as PolicyModeFilter }
  }
  if (field === "area" && (POLICY_AREA_ORDER as string[]).includes(value)) {
    return { ...state, area: value as PolicyArea }
  }
  if (field === "changed") return { ...state, changed: value === "1" || value === "true" || value === "snapshot" }
  return state
}

/** Remove the filter a token renders, by the token order `policyQueryTokens` uses. */
export function clearPolicyToken(state: PolicyListStateV2, index: number): PolicyListStateV2 {
  const tokens = policyQueryTokens(state)
  const token = tokens[index]
  if (!token) return state
  if (token.field === "text") return { ...state, q: "" }
  if (token.field === "effect") return { ...state, effect: "all" }
  if (token.field === "mode") return { ...state, mode: "all" }
  if (token.field === "area") return { ...state, area: "all" }
  if (token.field === "changed") return { ...state, changed: false }
  return state
}
