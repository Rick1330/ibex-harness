import { computed } from "vue"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import {
  MEMORY_CATEGORY_LABELS,
  MEMORY_SOURCE_LABELS,
  MEMORY_STATUS_LABELS,
  MEMORY_VISIBILITY_LABELS,
  memorySessionHref,
} from "@/lib/memory-list"
import type { ProposedMemoryEvent, ProposedMemoryLineage } from "@/lib/v2-contracts"
import type { MemoryRetrievalRow } from "@/lib/memory-content"
import { describeMemoryReadFailure, type MemoryReadFailure } from "@/lib/memory-read"
import { safeMemoryReturn } from "@/lib/return-to"
import { shortId } from "@/lib/session-list"
import type {
  OperatorMemoryDetail,
  OperatorMemoryLineage,
  OperatorMemoryLineageEdge,
  OperatorMemoryLineageTarget,
} from "~~/shared/operator/contracts"

/**
 * View model for the memory detail shell and its five tabs (boards 21–24).
 *
 * Two layers, kept apart on purpose:
 *
 * - **live** — `operator.memories.read.v1` (`/api/operator/memories/:id`) carries
 *   classification, lifecycle, provenance ids, counters and the typed lineage
 *   graph. Everything a tab states about *this* memory is derived from those
 *   fields only.
 * - **proposed** — the remembered text, the lifecycle event log and the
 *   retrieval list have a typed proposed contract (`app/lib/v2-contracts`) and no
 *   served route. They reach the page through the seam with
 *   `availability: "preview"`, so the resolution is always reported as `fixture`,
 *   and every panel that renders one carries the design's own "Proposed contract"
 *   chip.
 *
 * The two layers can describe different memories: the fixture is a labelled
 * fixture for a reserved memory, and a live read returns a real one. The page
 * states that difference rather than letting a reader assume the content is this
 * record's capture.
 */

export type MemoryTabId = "overview" | "history" | "retrievals" | "lineage" | "evidence"

export const MEMORY_TABS: { id: MemoryTabId; label: string; segment: string }[] = [
  { id: "overview", label: "Summary", segment: "" },
  { id: "history", label: "History", segment: "history" },
  { id: "retrievals", label: "Retrievals", segment: "retrievals" },
  { id: "lineage", label: "Lineage", segment: "lineage" },
  { id: "evidence", label: "Evidence", segment: "evidence" },
]

/** The tab a nested route renders, read from the path so the links and the page agree. */
export function memoryTabFromPath(path: string): MemoryTabId {
  const segments = path.split("/").filter(Boolean)
  const segment = segments.length > 2 ? segments[2] : ""
  return MEMORY_TABS.find((tab) => tab.segment === segment)?.id ?? "overview"
}

/**
 * The route for one tab, carrying the list this memory was opened from.
 *
 * The back link has to survive a tab change, so `return` travels with every tab
 * href and is re-encoded once, not nested inside the previous one.
 */
export function memoryTabHrefs(memoryId: string, returnTo: string | null): Record<MemoryTabId, string> {
  const base = `/memories/${encodeURIComponent(memoryId)}`
  const carries = returnTo !== null && returnTo !== "" && returnTo !== "/memories" && returnTo !== base
  const suffix = carries ? `?return=${encodeURIComponent(returnTo)}` : ""
  return {
    overview: `${base}${suffix}`,
    history: `${base}/history${suffix}`,
    retrievals: `${base}/retrievals${suffix}`,
    lineage: `${base}/lineage${suffix}`,
    evidence: `${base}/evidence${suffix}`,
  }
}

/* ------------------------------------------------------------------ */
/* Header                                                              */
/* ------------------------------------------------------------------ */

export const MEMORY_POSITION_SOURCE = "operator.memories.read.v1"
export const MEMORY_POSITION_REASON = "position in the list is not in this contract"
export const MEMORY_NEIGHBOUR_REASON = "neighbouring memories are not in this contract"

export type MemoryHeaderChip = { key: string; value: string; mono: boolean; title?: string }

/** The identity chips under the title, in board 21's order. */
export function memoryHeaderChips(memory: OperatorMemoryDetail): MemoryHeaderChip[] {
  const chips: MemoryHeaderChip[] = [
    { key: "memory", value: memory.id, mono: true, title: "Memory ID" },
    { key: "category", value: memory.category, mono: false },
    { key: "confidence", value: `confidence ${memory.confidence.toFixed(2)}`, mono: true },
  ]
  for (const tag of memory.tags) chips.push({ key: `tag-${tag}`, value: `#${tag}`, mono: true })
  return chips
}

/**
 * The entity `h1`.
 *
 * The remembered text is proposed contract text, so it is only the memory's title
 * when the proposed contract **is** this record. A live memory the proposed
 * fixture does not cover keeps its own identity: a fixture sentence must never be
 * printed as a real record's name.
 */
export function memoryDetailTitle(options: {
  memoryId: string
  proposedMemoryId: string
  proposedText: string | null
}): string {
  if (options.proposedMemoryId !== options.memoryId || !options.proposedText) {
    return `Memory ${shortId(options.memoryId)}`
  }
  return `“${options.proposedText}”`
}

/** The same statement for the proposed memory contract. */
export function memoryContentMismatch(proposedMemoryId: string, memoryId: string): string | null {
  if (proposedMemoryId === memoryId) return null
  return `The proposed memory contract is a labelled fixture (memory ${proposedMemoryId}). It is not a record of ${shortId(memoryId)}.`
}

/* ------------------------------------------------------------------ */
/* Overview                                                            */
/* ------------------------------------------------------------------ */

export type MemoryCounter = {
  label: string
  value: string
  helper: string
  tone?: "default" | "warning" | "critical" | "success"
}

/** The counters strip. `Content tokens` is the live count, never the text. */
export function memoryCounters(memory: OperatorMemoryDetail): MemoryCounter[] {
  return [
    {
      label: "Content tokens",
      value: formatGovernNumber(memory.content_tokens),
      helper: "Token count only; content is proposed",
    },
    {
      label: "Retrievals",
      value: formatGovernNumber(memory.retrieval_count),
      helper: memory.last_retrieved_at
        ? `Last ${formatGovernStamp(memory.last_retrieved_at)}`
        : "No retrieval recorded",
    },
    {
      label: "Lifecycle revision",
      value: String(memory.lifecycle_revision),
      helper: memory.tombstoned ? "Tombstoned" : "Not tombstoned",
    },
    {
      label: "PII",
      value: memory.pii_detected ? "Detected" : "None",
      helper: !memory.pii_detected ? "None detected" : memory.pii_redacted ? "Detected and redacted" : "Detected, not redacted",
      tone: memory.pii_detected && !memory.pii_redacted ? "warning" : "default",
    },
  ]
}

export type MemoryIdentityItem = {
  label: string
  value: string
  mono?: boolean
}

/** The identity/classification list. `Agent ID` is the full served UUID. */
export function memoryIdentity(memory: OperatorMemoryDetail): MemoryIdentityItem[] {
  return [
    { label: "Memory ID", value: memory.id, mono: true },
    { label: "Agent ID", value: memory.agent_id, mono: true },
    { label: "Session ID", value: memory.session_id ?? "Not attached", mono: true },
    { label: "Category", value: MEMORY_CATEGORY_LABELS[memory.category] },
    { label: "Source", value: MEMORY_SOURCE_LABELS[memory.source] },
    { label: "Visibility", value: MEMORY_VISIBILITY_LABELS[memory.visibility] },
    { label: "Confidence", value: memory.confidence.toFixed(2), mono: true },
    { label: "Usefulness", value: memory.usefulness_score.toFixed(2), mono: true },
    { label: "Created", value: formatGovernStamp(memory.created_at), mono: true },
    { label: "Updated", value: formatGovernStamp(memory.updated_at), mono: true },
  ]
}

export type MemoryProvenance = {
  sourceLabel: string
  sessionId: string | null
  createdLabel: string
  updatedLabel: string
  validFromLabel: string
  validUntilLabel: string
  expiresLabel: string
}

export function memoryProvenance(memory: OperatorMemoryDetail): MemoryProvenance {
  return {
    sourceLabel: MEMORY_SOURCE_LABELS[memory.source],
    sessionId: memory.session_id,
    createdLabel: formatGovernStamp(memory.created_at),
    updatedLabel: formatGovernStamp(memory.updated_at),
    validFromLabel: formatGovernStamp(memory.valid_from),
    validUntilLabel: memory.valid_until ? formatGovernStamp(memory.valid_until) : "No end recorded",
    expiresLabel: memory.expires_at ? formatGovernStamp(memory.expires_at) : "No expiry recorded",
  }
}

/** Fields the design's provenance card fills that no contract carries. */
export const MEMORY_PROVENANCE_MISSING = [
  { label: "Source message", source: "v2-contracts/memory" },
  { label: "Source turn", source: "v2-contracts/memory" },
  { label: "Extractor", source: "v2-contracts/memory" },
  { label: "Dedup check", source: "v2-contracts/memory" },
]

/* ------------------------------------------------------------------ */
/* History                                                             */
/* ------------------------------------------------------------------ */

export type MemoryEventRow = {
  id: string
  type: ProposedMemoryEvent["type"]
  typeLabel: string
  at: string
  atLabel: string
  note: string | null
  originSessionId: string | null
  originRunId: string | null
}

const EVENT_LABELS: Record<ProposedMemoryEvent["type"], string> = {
  extracted: "Extracted",
  inserted: "Inserted",
  updated: "Updated",
  merged: "Merged",
  quarantined: "Quarantined",
  deleted: "Deleted",
}

export function memoryEventRows(events: ProposedMemoryEvent[], memoryId: string): MemoryEventRow[] {
  return events
    .filter((event) => event.memory_id === memoryId)
    .sort((left, right) => Date.parse(left.at) - Date.parse(right.at))
    .map((event) => ({
      id: event.event_id,
      type: event.type,
      typeLabel: EVENT_LABELS[event.type],
      at: event.at,
      atLabel: formatGovernStamp(event.at),
      note: event.note,
      originSessionId: event.origin_session_id,
      originRunId: event.origin_run_id,
    }))
}

/* ------------------------------------------------------------------ */
/* Retrievals                                                          */
/* ------------------------------------------------------------------ */

export type RetrievalScoreBucket = "0.00-0.50" | "0.50-0.80" | "0.80-1.00"

export const RETRIEVAL_SCORE_LABELS: Record<RetrievalScoreBucket, string> = {
  "0.00-0.50": "0.00 – 0.49",
  "0.50-0.80": "0.50 – 0.79",
  "0.80-1.00": "0.80 – 1.00",
}

export function retrievalScoreBucket(score: number): RetrievalScoreBucket {
  if (score < 0.5) return "0.00-0.50"
  if (score < 0.8) return "0.50-0.80"
  return "0.80-1.00"
}

export type RetrievalFilters = {
  search: string
  packed: "yes" | "no" | null
  turn: number | null
  score: RetrievalScoreBucket | null
}

export const DEFAULT_RETRIEVAL_FILTERS: RetrievalFilters = {
  search: "",
  packed: null,
  turn: null,
  score: null,
}

export function retrievalMatches(row: MemoryRetrievalRow, filters: RetrievalFilters): boolean {
  if (filters.packed !== null && row.injected !== (filters.packed === "yes")) return false
  if (filters.turn !== null && row.turn !== filters.turn) return false
  if (filters.score !== null && retrievalScoreBucket(row.score) !== filters.score) return false
  const needle = filters.search.trim().toLowerCase()
  if (!needle) return true
  return [row.sessionId, row.sessionShort, String(row.turn), row.scoreLabel, row.rankLabel]
    .join(" ")
    .toLowerCase()
    .includes(needle)
}

export function filterRetrievalRows(rows: MemoryRetrievalRow[], filters: RetrievalFilters): MemoryRetrievalRow[] {
  return rows.filter((row) => retrievalMatches(row, filters))
}

export type RetrievalFacets = {
  packed: { value: "yes" | "no"; label: string; count: number; selected: boolean }[]
  turn: { value: string; label: string; count: number; selected: boolean }[]
  score: { value: RetrievalScoreBucket; label: string; count: number; selected: boolean }[]
}

export function buildRetrievalFacets(rows: MemoryRetrievalRow[], filters: RetrievalFilters): RetrievalFacets {
  const withoutPacked = rows.filter((row) => retrievalMatches(row, { ...filters, packed: null }))
  const withoutTurn = rows.filter((row) => retrievalMatches(row, { ...filters, turn: null }))
  const withoutScore = rows.filter((row) => retrievalMatches(row, { ...filters, score: null }))
  const turns = [...new Set(rows.map((row) => row.turn))].sort((left, right) => left - right)
  return {
    packed: ([
      { value: "yes" as const, label: "Packed", count: withoutPacked.filter((row) => row.injected).length },
      { value: "no" as const, label: "No, budget", count: withoutPacked.filter((row) => !row.injected).length },
    ]).map((entry) => ({ ...entry, selected: filters.packed === entry.value })),
    turn: turns.map((turn) => ({
      value: String(turn),
      label: `Turn ${turn}`,
      count: withoutTurn.filter((row) => row.turn === turn).length,
      selected: filters.turn === turn,
    })),
    score: (["0.80-1.00", "0.50-0.80", "0.00-0.50"] as RetrievalScoreBucket[]).map((bucket) => ({
      value: bucket,
      label: RETRIEVAL_SCORE_LABELS[bucket],
      count: withoutScore.filter((row) => retrievalScoreBucket(row.score) === bucket).length,
      selected: filters.score === bucket,
    })),
  }
}

/* ------------------------------------------------------------------ */
/* Lineage                                                             */
/* ------------------------------------------------------------------ */

export type LineageNodeTone = "memory" | "neutral" | "warn"
export type LineageNode = {
  id: string
  label: string
  detail: string
  tone: LineageNodeTone
  /** True when the value came from the proposed contract, not the live record. */
  proposed: boolean
}

/**
 * The delivery path for one memory: source → extraction → merge → memory → use.
 *
 * Every node is either a served field or explicitly proposed; a node the
 * contracts cannot fill says so in its detail rather than drawing an empty box.
 */
export function memoryLineageNodes(memory: OperatorMemoryDetail, proposedSessionId: string | null): LineageNode[] {
  const source = memory.session_id ?? proposedSessionId
  return [
    {
      id: "source",
      label: "Source",
      detail: source ? `session ${shortId(source)}` : "No source session recorded",
      tone: "neutral",
      proposed: memory.session_id === null && proposedSessionId !== null,
    },
    {
      id: "extraction",
      label: "Extraction",
      detail: `${MEMORY_SOURCE_LABELS[memory.source]} · confidence ${memory.confidence.toFixed(2)}`,
      tone: "neutral",
      proposed: false,
    },
    {
      id: "merge",
      label: "Merge",
      detail: memory.lineage.merged_into ? `merged into ${shortId(memory.lineage.merged_into.id)}` : "No merge recorded",
      tone: memory.lineage.merged_into ? "warn" : "neutral",
      proposed: false,
    },
    {
      id: "memory",
      label: "Memory",
      detail: `${shortId(memory.id)} · ${MEMORY_STATUS_LABELS[memory.status]}`,
      tone: "memory",
      proposed: false,
    },
    {
      id: "use",
      label: "Use",
      detail: `${formatGovernNumber(memory.retrieval_count)} recorded ${memory.retrieval_count === 1 ? "retrieval" : "retrievals"}`,
      tone: "neutral",
      proposed: false,
    },
  ]
}

export type LineageEndpoint = {
  id: string
  status: OperatorMemoryLineageTarget["status"]
  tombstoned: boolean
  label: string
}

function endpoint(target: OperatorMemoryLineageTarget | null): LineageEndpoint | null {
  if (!target) return null
  return { ...target, label: shortId(target.id) }
}

export type MemoryLineageSummary = {
  supersededBy: LineageEndpoint | null
  mergedInto: LineageEndpoint | null
  tip: LineageEndpoint | null
  replaces: OperatorMemoryLineageEdge[]
  replacedBy: OperatorMemoryLineageEdge[]
  edgesTruncated: boolean
  hasLineage: boolean
}

export function memoryLineageSummary(lineage: OperatorMemoryLineage): MemoryLineageSummary {
  return {
    supersededBy: endpoint(lineage.superseded_by),
    mergedInto: endpoint(lineage.merged_into),
    tip: endpoint(lineage.tip),
    replaces: lineage.replaces,
    replacedBy: lineage.replaced_by,
    edgesTruncated: lineage.edges_truncated,
    hasLineage:
      lineage.superseded_by !== null ||
      lineage.merged_into !== null ||
      lineage.replaces.length > 0 ||
      lineage.replaced_by.length > 0,
  }
}

/**
 * A target is linkable only while it is a live-visible record.
 *
 * The detail route serves retained rows, so a tombstoned or deleted target would
 * resolve — but linking to it would read as a live successor, which it is not.
 */
export function lineageTargetLinkable(target: { status: string; tombstoned: boolean }): boolean {
  return !target.tombstoned && target.status !== "deleted"
}

export function memoryHref(memoryId: string, returnTo: string): string {
  return `/memories/${encodeURIComponent(memoryId)}?return=${encodeURIComponent(returnTo)}`
}

export const LINEAGE_RELATIONSHIP_LABELS: Record<OperatorMemoryLineageEdge["relationship_type"], string> = {
  supersedes: "Supersedes",
  contradicts: "Contradicts",
  specializes: "Specializes",
  generalizes: "Generalizes",
  merged_from: "Merged from",
  derived_from: "Derived from",
}

export type MemoryLineageRelation = {
  id: string
  /** Short display id for the target record. */
  label: string
  role: "Supersedes" | "Superseded by"
  status: OperatorMemoryLineageTarget["status"]
  state: string
  linkable: boolean
}

function relationState(status: OperatorMemoryLineageTarget["status"], tombstoned: boolean): string {
  return tombstoned ? `${status} · tombstoned` : status
}

/**
 * The primary supersession links the lineage map and lifecycle chain show.
 *
 * One link per direction: the `Supersedes / superseded by` and `Related`
 * panels below carry every edge with its relationship type and confidence, so
 * the diagram stays readable while the full edge list stays one panel down.
 */
export function memoryLineageRelations(lineage: OperatorMemoryLineage): MemoryLineageRelation[] {
  const summary = memoryLineageSummary(lineage)
  const relations: MemoryLineageRelation[] = []
  let replacedBy: { id: string; status: OperatorMemoryLineageTarget["status"]; tombstoned: boolean } | null = null
  if (summary.supersededBy) {
    replacedBy = {
      id: summary.supersededBy.id,
      status: summary.supersededBy.status,
      tombstoned: summary.supersededBy.tombstoned,
    }
  } else {
    const incomingSupersedes = summary.replacedBy.find((edge) => edge.relationship_type === "supersedes")
    if (incomingSupersedes) {
      replacedBy = {
        id: incomingSupersedes.memory_id,
        status: incomingSupersedes.status,
        tombstoned: incomingSupersedes.tombstoned,
      }
    }
  }
  if (replacedBy) {
    relations.push({
      id: replacedBy.id,
      label: shortId(replacedBy.id),
      role: "Superseded by",
      status: replacedBy.status,
      state: relationState(replacedBy.status, replacedBy.tombstoned),
      linkable: lineageTargetLinkable(replacedBy),
    })
  }
  const supersedes = summary.replaces.find((edge) => edge.relationship_type === "supersedes")
  if (supersedes) {
    relations.push({
      id: supersedes.memory_id,
      label: shortId(supersedes.memory_id),
      role: "Supersedes",
      status: supersedes.status,
      state: relationState(supersedes.status, supersedes.tombstoned),
      linkable: lineageTargetLinkable(supersedes),
    })
  }
  return relations
}

export type MemoryLineageOrigin = {
  sessionId: string | null
  sessionHref: string | null
  sessionLabel: string
  /** The proposed session id, only when the live record carries no session. */
  proposedSessionId: string | null
  proposedSessionLabel: string | null
  relations: MemoryLineageRelation[]
}

/** The origin column of the lineage map: source session plus supersession links. */
export function memoryLineageOrigin(
  memory: OperatorMemoryDetail,
  proposedSessionId: string | null,
): MemoryLineageOrigin {
  const proposedOnly = memory.session_id === null && proposedSessionId !== null
  const proposedSessionLabel = proposedSessionId ? `session ${shortId(proposedSessionId)}` : null
  return {
    sessionId: memory.session_id,
    sessionHref: memorySessionHref(memory.session_id),
    sessionLabel: memory.session_id ? `session ${shortId(memory.session_id)}` : "No source session recorded",
    proposedSessionId: proposedOnly ? proposedSessionId : null,
    proposedSessionLabel: proposedOnly ? proposedSessionLabel : null,
    relations: memoryLineageRelations(memory.lineage),
  }
}

export type MemoryLineageUse = {
  count: number
  label: string
  lastRetrievedLabel: string | null
  retrievalsHref: string | null
}

/** The uses column of the lineage map: the served retrieval counter only. */
export function memoryLineageUse(memory: OperatorMemoryDetail, returnTo: string): MemoryLineageUse {
  const count = memory.retrieval_count
  const unit = count === 1 ? "retrieval" : "retrievals"
  return {
    count,
    label: count === 0 ? "No retrievals recorded" : `${formatGovernNumber(count)} recorded ${unit}`,
    lastRetrievedLabel: memory.last_retrieved_at ? `Last ${formatGovernStamp(memory.last_retrieved_at)}` : null,
    retrievalsHref: count > 0 ? memoryTabHrefs(memory.id, returnTo).retrievals : null,
  }
}

export type MemoryLifecycleSteps = {
  extraction: {
    createdAtLabel: string
    title: string
    sessionLabel: string
    sessionHref: string | null
    proposedSessionLabel: string | null
  }
  relations: MemoryLineageRelation[]
  record: {
    eyebrow: string
    title: string
    createdLabel: string
    updatedLabel: string
  }
}

/** The lifecycle chain above the edge panels: source/extraction, change, record. */
export function memoryLifecycleSteps(
  memory: OperatorMemoryDetail,
  proposedSessionId: string | null,
): MemoryLifecycleSteps {
  const origin = memoryLineageOrigin(memory, proposedSessionId)
  return {
    extraction: {
      createdAtLabel: formatGovernStamp(memory.created_at),
      title: `${MEMORY_SOURCE_LABELS[memory.source]} · confidence ${memory.confidence.toFixed(2)}`,
      sessionLabel: origin.sessionLabel,
      sessionHref: origin.sessionHref,
      proposedSessionLabel: origin.proposedSessionLabel,
    },
    relations: origin.relations,
    record: {
      eyebrow: `${memory.id} · ${MEMORY_STATUS_LABELS[memory.status]}`,
      title: `${MEMORY_CATEGORY_LABELS[memory.category]} memory`,
      createdLabel: formatGovernStamp(memory.created_at),
      updatedLabel: formatGovernStamp(memory.updated_at),
    },
  }
}

/** The proposed lineage for this memory, when the proposed contract covers it. */
export type ProposedLineage = {
  supersedes: string | null
  mergedInto: string | null
  events: ProposedMemoryEvent[]
} | null

export function proposedLineage(lineage: ProposedMemoryLineage, memoryId: string): ProposedLineage {
  if (lineage.memory_id !== memoryId) return null
  return { supersedes: lineage.supersedes, mergedInto: lineage.merged_into, events: lineage.events }
}

/* ------------------------------------------------------------------ */
/* Evidence                                                            */
/* ------------------------------------------------------------------ */

export type MemoryEvidenceVerdict = {
  tone: "healthy" | "attention" | "unknown"
  title: string
  body: string
  meta: string
}

/**
 * The Evidence verdict (board 24).
 *
 * It is a statement about the record, not a delivery guarantee: the memory read
 * carries classification, lifecycle and counters, and nothing about the write
 * outbox, the vector store, retention or erasure. The copy says exactly what the
 * numbers cover.
 */
export function memoryEvidenceVerdict(memory: OperatorMemoryDetail): MemoryEvidenceVerdict {
  const fence = `revision ${formatGovernNumber(memory.lifecycle_revision)}`
  if (memory.tombstoned || memory.status === "deleted") {
    return {
      tone: "unknown",
      title: "This memory is tombstoned",
      body: `Retained with lifecycle state ${memory.status}, ${fence}; delivery, retention and erasure are not claimed.`,
      meta: `operator.memories.read.v1 · ${fence}`,
    }
  }
  if (memory.pii_detected && !memory.pii_redacted) {
    return {
      tone: "attention",
      title: "This record holds unredacted PII",
      body: `Detected PII was not redacted, ${fence}; the PII itself is not in this contract.`,
      meta: `operator.memories.read.v1 · ${fence}`,
    }
  }
  return {
    tone: "healthy",
    title: "This memory record is accounted for",
    body: `Classification, lifecycle and usage counters are present, ${fence}; delivery, retention and erasure are not claimed.`,
    meta: `operator.memories.read.v1 · ${fence}`,
  }
}

export type MemoryKvItem = { label: string; value: string; mono?: boolean }

export function memoryWriteEvidence(memory: OperatorMemoryDetail): MemoryKvItem[] {
  return [
    { label: "Source", value: MEMORY_SOURCE_LABELS[memory.source] },
    { label: "Written by", value: `agent ${shortId(memory.agent_id)}`, mono: true },
    { label: "Source session", value: memory.session_id ?? "Not attached", mono: true },
    { label: "Created", value: formatGovernStamp(memory.created_at), mono: true },
    { label: "Token count", value: formatGovernNumber(memory.content_tokens), mono: true },
    { label: "Lifecycle revision", value: String(memory.lifecycle_revision), mono: true },
  ]
}

/** Fields the write-evidence panel needs and the contract does not carry. */
export const MEMORY_WRITE_MISSING = [
  { label: "Outbox row", source: "operator.evidence.summary.v1" },
  { label: "Projection stores", source: "operator.evidence.summary.v1" },
  { label: "Vector presence", source: "operator.evidence.summary.v1" },
]

export function memoryRetention(memory: OperatorMemoryDetail): MemoryKvItem[] {
  return [
    { label: "Visibility", value: MEMORY_VISIBILITY_LABELS[memory.visibility] },
    { label: "Retained until", value: memory.expires_at ? formatGovernStamp(memory.expires_at) : "No expiry recorded", mono: true },
    { label: "Valid from", value: formatGovernStamp(memory.valid_from), mono: true },
    { label: "Valid until", value: memory.valid_until ? formatGovernStamp(memory.valid_until) : "No end recorded", mono: true },
    { label: "Tombstoned", value: memory.tombstoned ? "Yes" : "No" },
  ]
}

export const MEMORY_RETENTION_MISSING = [
  { label: "Subject", source: "operator.memories.read.v1" },
  { label: "Erasure requests", source: "operator.evidence.deletions.v1" },
  { label: "Retention policy", source: "operator.policies.snapshots.v1" },
]

export function memoryAudit(memory: OperatorMemoryDetail): MemoryKvItem[] {
  return [
    { label: "PII detected", value: memory.pii_detected ? "Yes" : "No" },
    { label: "PII redacted", value: memory.pii_redacted ? "Yes" : "No" },
    { label: "Lifecycle revision", value: String(memory.lifecycle_revision), mono: true },
    { label: "Updated", value: formatGovernStamp(memory.updated_at), mono: true },
  ]
}

export const MEMORY_AUDIT_MISSING = [
  { label: "Content reveals", source: "operator.audit.list.v1" },
  { label: "Exports", source: "operator.audit.export.v1" },
  { label: "Policy at write", source: "operator.policies.snapshots.v1" },
]

/* ------------------------------------------------------------------ */
/* Live reads                                                          */
/* ------------------------------------------------------------------ */

/** The API's page cap. The agent-name join cannot see agents outside this page. */
export const MEMORY_AGENT_QUERY = new URLSearchParams({ limit: "100" })

/* ------------------------------------------------------------------ */
/* The read                                                            */
/* ------------------------------------------------------------------ */

export type MemoryDetailRead = {
  memoryId: string
  memory: OperatorMemoryDetail | null
  agentName: string | null
  loading: boolean
  error: unknown
  failure: MemoryReadFailure | null
  notFound: boolean
  authStatus: 401 | 403 | null
  tab: MemoryTabId
  returnTo: string
  retry: () => Promise<void>
}

/**
 * The one memory detail read, shared by the shell and its tabs.
 *
 * `useOperatorMemory` keys its `useAsyncData` by the request URL, so the shell and
 * a tab that calls this composable share one read: the server issues one request
 * and the payload is written once. The failure is derived from the serialised
 * error rather than recorded in page state, so the server and the hydrated
 * browser classify it identically.
 */
export function useMemoryDetail(): MemoryDetailRead {
  const route = useRoute()
  const memoryId = computed(() => String(route.params.memoryId ?? ""))
  const state = useOperatorMemory(() => memoryId.value)
  const agents = useOperatorAgents(() => MEMORY_AGENT_QUERY)
  const memory = computed(() => state.data.value ?? null)
  const agentName = computed(() => {
    const agentId = memory.value?.agent_id
    if (!agentId) return null
    return (agents.data.value?.data ?? []).find((agent) => agent.id === agentId)?.name ?? null
  })
  const failure = computed<MemoryReadFailure | null>(() =>
    state.error.value ? describeMemoryReadFailure(state.error.value) : null,
  )
  const authStatus = computed<401 | 403 | null>(() =>
    failure.value?.status === 401 || failure.value?.status === 403 ? failure.value.status : null,
  )
  return {
    get memoryId(): string {
      return memoryId.value
    },
    get memory(): OperatorMemoryDetail | null {
      return memory.value
    },
    get agentName(): string | null {
      return agentName.value
    },
    get loading(): boolean {
      return !memory.value && !failure.value && (state.status.value === "pending" || state.status.value === "idle")
    },
    get error(): unknown {
      return state.error.value
    },
    get failure(): MemoryReadFailure | null {
      return failure.value
    },
    get notFound(): boolean {
      return failure.value?.status === 404
    },
    get authStatus(): 401 | 403 | null {
      return authStatus.value
    },
    get tab(): MemoryTabId {
      return memoryTabFromPath(route.path)
    },
    get returnTo(): string {
      return safeMemoryReturn(route.query.return)
    },
    retry: async () => {
      await state.refresh()
    },
  }
}
