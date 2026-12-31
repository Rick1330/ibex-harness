import { formatGovernNumber } from "./govern-format"
import { shortId } from "./session-list"
import type { MemoryCategory, MemoryStatus, OperatorAgent, OperatorMemory } from "~~/shared/operator/contracts"

/**
 * View model for the Memories index and the memory detail record.
 *
 * `operator.memories.read.v1` is metadata-only: it carries classification,
 * lifecycle, provenance ids and usage counters, and no remembered text. Every
 * value below is a field the contract returns; the text, the event log and the
 * retrieval list are proposed contracts and are added one layer up, never
 * estimated here. The agent name is joined from the agents projection because the
 * API has no memories-by-agent-name read; an agent outside that read keeps the id
 * the memory itself carries.
 */

export type MemorySource = OperatorMemory["source"]
export type MemoryVisibility = OperatorMemory["visibility"]

export const MEMORY_STATUS_ORDER: MemoryStatus[] = [
  "active",
  "superseded",
  "merged_into",
  "archived",
  "quarantined",
  "deleted",
]

export const MEMORY_STATUS_LABELS: Record<MemoryStatus, string> = {
  active: "active",
  superseded: "superseded",
  merged_into: "merged",
  archived: "archived",
  quarantined: "quarantined",
  deleted: "deleted",
}

/**
 * What each served status means, for the one-line explanation under the preview
 * header. The read carries the status itself; this copy describes the status
 * vocabulary and never claims a cause or a next step the contract does not carry.
 */
export const MEMORY_STATUS_EXPLANATIONS: Record<MemoryStatus, string> = {
  active: "Active: retrievable and eligible for context injection.",
  superseded: "Superseded: replaced by a newer memory and kept for lineage.",
  merged_into: "Merged: this record was merged into another memory.",
  archived: "Archived: retained, but no longer retrieved.",
  quarantined: "Quarantined: held back from injection pending review.",
  deleted: "Deleted: tombstoned and excluded from retrieval.",
}

export function memoryStatusExplanation(status: MemoryStatus): string {
  return MEMORY_STATUS_EXPLANATIONS[status]
}

export const MEMORY_CATEGORY_ORDER: MemoryCategory[] = [
  "factual",
  "preference",
  "behavioral",
  "episodic",
  "procedural",
]

/**
 * Capitalised deliberately: the table cell prints the contract's own lower-case
 * value, so a facet label or a select option cannot be mistaken for the cell.
 */
export const MEMORY_CATEGORY_LABELS: Record<MemoryCategory, string> = {
  factual: "Factual",
  preference: "Preference",
  behavioral: "Behavioral",
  episodic: "Episodic",
  procedural: "Procedural",
}

export const MEMORY_SOURCE_ORDER: MemorySource[] = ["extracted", "user_provided", "imported", "inferred"]

export const MEMORY_SOURCE_LABELS: Record<MemorySource, string> = {
  extracted: "Extracted",
  user_provided: "User provided",
  imported: "Imported",
  inferred: "Inferred",
}

export const MEMORY_VISIBILITY_LABELS: Record<MemoryVisibility, string> = {
  agent: "Agent-private",
  org: "Organization",
  session: "Session",
}

/** Display in the agent cell when the joined agent read does not carry the id. */
export const MEMORY_AGENT_NOT_JOINED_NOTE = "Name not in this agent page"

/** Display in the agent cell when the agents read itself did not return. */
export const MEMORY_AGENT_READ_FAILED_NOTE = "Agent read unavailable"

export type MemoryAgentLabel = {
  id: string
  name: string | null
  slug: string | null
}

export type MemoryListRow = {
  id: string
  shortId: string
  category: MemoryCategory
  status: MemoryStatus
  source: MemorySource
  sourceLabel: string
  agentId: string
  agentName: string | null
  agentSlug: string | null
  sessionId: string | null
  /** What `Extracted from` names: a source session, an import, or a reason. */
  extractedFrom: string
  confidence: number
  confidenceLabel: string
  contentTokens: number
  retrievalCount: number
  retrievalLabel: string
  lastRetrievedAt: string | null
  piiDetected: boolean
  piiRedacted: boolean
  pinned: boolean
  tags: string[]
  visibility: MemoryVisibility
  lifecycleRevision: number
  tombstoned: boolean
  validUntil: string | null
  expiresAt: string | null
  createdAt: string
  updatedAt: string
  /** True when no retrieval is recorded. A read fact, not an estimate. */
  neverRetrieved: boolean
  /** `source === "imported"`. */
  imported: boolean
}

export type MemorySegment = {
  id: "all" | MemoryStatus
  label: string
  count: number
}

export type MemoryColumnId = "tokens" | "tags"

export type MemoryFilterOption = { value: string; label: string }

export const MEMORY_OPTIONAL_COLUMNS: { id: MemoryColumnId; label: string }[] = [
  { id: "tokens", label: "Content tokens" },
  { id: "tags", label: "Tags" },
]

/**
 * The eight columns the board requires. `Content tokens` is one of them, so it
 * renders by default; `Tags` stays opt-in.
 */
export const DEFAULT_MEMORY_COLUMNS: MemoryColumnId[] = ["tokens"]

export const MEMORY_CONFIDENCE_BUCKETS = ["0.00-0.50", "0.50-0.80", "0.80-1.00"] as const
export type MemoryConfidenceBucket = (typeof MEMORY_CONFIDENCE_BUCKETS)[number]

export const MEMORY_CONFIDENCE_LABELS: Record<MemoryConfidenceBucket, string> = {
  "0.00-0.50": "Under 0.50",
  "0.50-0.80": "0.50 – 0.79",
  "0.80-1.00": "0.80 – 1.00",
}

export const MEMORY_FLAGS = ["pii", "pinned", "never_retrieved"] as const
export type MemoryFlag = (typeof MEMORY_FLAGS)[number]

export const MEMORY_FLAG_LABELS: Record<MemoryFlag, string> = {
  pii: "Contains PII",
  pinned: "Pinned",
  never_retrieved: "Never retrieved",
}

function agentLabels(agents: OperatorAgent[]): Map<string, MemoryAgentLabel> {
  const index = new Map<string, MemoryAgentLabel>()
  for (const agent of agents) index.set(agent.id, { id: agent.id, name: agent.name, slug: agent.slug })
  return index
}

function extractedFromLabel(source: MemorySource, sessionId: string | null): string {
  if (sessionId) return `session ${shortId(sessionId)}`
  if (source === "imported") return "import"
  if (source === "inferred") return "inferred"
  if (source === "user_provided") return "user provided"
  return "no source session"
}

/** The session route for a served `session_id`, or null when none is attached. */
export function memorySessionHref(sessionId: string | null): string | null {
  if (!sessionId) return null
  return `/sessions/${encodeURIComponent(sessionId)}`
}

const MEMORY_ROW_CONTROL_SELECTOR =
  "a, button, input, select, textarea, [role='button'], [role='link']"

export type MemoryRowKeyIntent = "select" | "open" | null

export function memoryRowControlTarget(target: unknown): boolean {
  if (!target || typeof target !== "object") return false
  const candidate = target as { closest?: unknown }
  if (typeof candidate.closest !== "function") return false
  return Boolean(candidate.closest(MEMORY_ROW_CONTROL_SELECTOR))
}

/**
 * The row-level keyboard action for a key event, or null when the row must leave
 * it alone. A focusable control inside the row owns its own Enter and Space, so
 * the row never activates a different record beneath the control.
 */
export function memoryRowKeyIntent(key: string, target: unknown): MemoryRowKeyIntent {
  if (memoryRowControlTarget(target)) return null
  if (key === "Enter") return "open"
  if (key === " " || key === "Spacebar") return "select"
  return null
}

export function toMemoryListRow(memory: OperatorMemory, agent: MemoryAgentLabel | undefined): MemoryListRow {
  return {
    id: memory.id,
    shortId: shortId(memory.id),
    category: memory.category,
    status: memory.status,
    source: memory.source,
    sourceLabel: MEMORY_SOURCE_LABELS[memory.source],
    agentId: memory.agent_id,
    agentName: agent?.name ?? null,
    agentSlug: agent?.slug ?? null,
    sessionId: memory.session_id,
    extractedFrom: extractedFromLabel(memory.source, memory.session_id),
    confidence: memory.confidence,
    confidenceLabel: memory.confidence.toFixed(2),
    contentTokens: memory.content_tokens,
    retrievalCount: memory.retrieval_count,
    retrievalLabel: formatGovernNumber(memory.retrieval_count),
    lastRetrievedAt: memory.last_retrieved_at,
    piiDetected: memory.pii_detected,
    piiRedacted: memory.pii_redacted,
    pinned: memory.pinned,
    tags: [...memory.tags],
    visibility: memory.visibility,
    lifecycleRevision: memory.lifecycle_revision,
    tombstoned: memory.tombstoned,
    validUntil: memory.valid_until,
    expiresAt: memory.expires_at,
    createdAt: memory.created_at,
    updatedAt: memory.updated_at,
    neverRetrieved: memory.retrieval_count === 0,
    imported: memory.source === "imported",
  }
}

/** Join the memory page against the agents page, bounded by what that read returned. */
export function toMemoryListRows(memories: OperatorMemory[], agents: OperatorAgent[]): MemoryListRow[] {
  const index = agentLabels(agents)
  return memories.map((memory) => toMemoryListRow(memory, index.get(memory.agent_id)))
}

/** The second line of the Agent cell: the slug, or why the name is missing. */
export function memoryAgentSecondary(row: MemoryListRow, readFailed: boolean): string {
  if (row.agentSlug) return row.agentSlug
  return readFailed ? MEMORY_AGENT_READ_FAILED_NOTE : MEMORY_AGENT_NOT_JOINED_NOTE
}

/** The PII cell. Redaction is a separate fact from detection. */
export function memoryPiiLabel(row: Pick<MemoryListRow, "piiDetected" | "piiRedacted">): string {
  if (!row.piiDetected) return "None"
  return row.piiRedacted ? "Redacted" : "Flagged"
}

export function matchesMemorySearch(row: MemoryListRow, query: string): boolean {
  const needle = query.trim().toLowerCase()
  if (!needle) return true
  const haystack = [
    row.id,
    row.category,
    row.status,
    row.source,
    row.tags.join(" "),
    row.agentName ?? "",
    row.agentSlug ?? "",
    row.agentId,
    row.sessionId ?? "",
  ]
    .join(" ")
    .toLowerCase()
  return haystack.includes(needle)
}

/** Tabs describe the rows that were actually loaded; counts are per page. */
export function memorySegments(rows: MemoryListRow[]): MemorySegment[] {
  const counts = new Map<MemoryStatus, number>()
  for (const row of rows) counts.set(row.status, (counts.get(row.status) ?? 0) + 1)
  const segments: MemorySegment[] = [{ id: "all", label: "All memories", count: rows.length }]
  for (const status of MEMORY_STATUS_ORDER) {
    const count = counts.get(status) ?? 0
    if (count > 0) segments.push({ id: status, label: MEMORY_STATUS_LABELS[status], count })
  }
  return segments
}

/** Distinct values that occur on the page, sorted for a page-scoped facet. */
export function memoryFacetValues(rows: MemoryListRow[], key: "category" | "status" | "source"): string[] {
  return [...new Set(rows.map((row) => row[key]))].sort((left, right) => left.localeCompare(right))
}

/** All distinct tags on the page, most frequent first, for the Tag facet. */
export function memoryTagCounts(rows: MemoryListRow[]): Map<string, number> {
  const counts = new Map<string, number>()
  for (const row of rows) {
    for (const tag of new Set(row.tags)) counts.set(tag, (counts.get(tag) ?? 0) + 1)
  }
  return counts
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Shown when a live-filter entry path is given anything but a full UUID. */
export const MEMORY_ID_FILTER_INVALID =
  "Enter the full UUID, for example 33333333-3333-4333-8333-333333333333."

/** Only a complete UUID is accepted: a truncated id would be a rejected request. */
export function parseMemoryIdFilter(value: string): string | null {
  const trimmed = value.trim().toLowerCase()
  return UUID_RE.test(trimmed) ? trimmed : null
}

/** Agent options for the server-side `agent_id` filter, including a selected agent outside the page. */
export function memoryAgentFilterOptions(agents: OperatorAgent[], selected: string | null): MemoryFilterOption[] {
  const options = agents
    .map((agent) => ({ value: agent.id, label: `${agent.name} · ${agent.slug}` }))
    .sort((left, right) => left.label.localeCompare(right.label))
  if (!selected) return options
  if (options.some((option) => option.value === selected)) return options
  return [{ value: selected, label: `${shortId(selected)} · not in this agent page` }, ...options]
}

export function memoryColumnVisible(columns: MemoryColumnId[], id: MemoryColumnId): boolean {
  return columns.includes(id)
}

export function toggleMemoryColumn(columns: MemoryColumnId[], id: MemoryColumnId): MemoryColumnId[] {
  if (columns.includes(id)) return columns.filter((column) => column !== id)
  return [...MEMORY_OPTIONAL_COLUMNS.map((column) => column.id)].filter(
    (column) => column === id || columns.includes(column),
  )
}
