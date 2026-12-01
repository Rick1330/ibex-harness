import { formatGovernClock, formatGovernShortDate } from "@/lib/govern-format"
import { resolveSurfaceResult, type SurfaceDataStatus, type SurfaceResolution, type SurfaceSource } from "@/lib/surface-data"
import type {
  ProposedMemoryContent,
  ProposedMemoryEvent,
  ProposedMemoryLineage,
  ProposedRetrieval,
} from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"
import type { MemoryRangePreset, MemoryRowContent } from "@/lib/memory-view"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The proposed-contract half of the Memories page.
 *
 * `operator.memories.read.v1` is a live surface, but it is metadata-only: it
 * carries no remembered text, no lifecycle event log and no retrieval list. Those
 * are modelled by `app/lib/v2-contracts` and have no served route, so they are
 * **design-only sub-contracts of a live surface**. This module hands them to the
 * page through the seam's pure resolver with `availability: "preview"`, which is
 * the one thing that makes `resolveSurfaceResult` return a labelled fixture
 * instead of reading live. The result is always reported as `fixture`, and the
 * page renders "Proposed contract" next to it — never "Live".
 *
 * The seam's registry rule is preserved in the other direction: a preview
 * *surface* still cannot be promoted to live, and a live surface read never falls
 * back to these fixtures. A failed memory read renders no rows, so no content is
 * joined and nothing here can appear.
 */

export type ProposedMemoryBundle = {
  content: ProposedMemoryContent
  events: ProposedMemoryEvent[]
  retrievals: ProposedRetrieval[]
  lineage: ProposedMemoryLineage
}

function proposed<T>(options: {
  cacheKey: string
  surfaceKey: SurfaceKey
  fixture: T
  what: string
}): SurfaceResolution<T> {
  const data = useAsyncData<SurfaceResolution<T>>(
    `proposed-contract:${options.cacheKey}`,
    () =>
      resolveSurfaceResult<T>({
        surfaceKey: options.surfaceKey,
        availability: "preview",
        readLive: async () => {
          throw new Error(`${options.what} is not part of a served contract yet.`)
        },
        fixture: () => options.fixture,
      }),
    { immediate: true, server: true, watch: [] },
  )
  return (
    data.data.value ?? {
      status: "fixture",
      data: options.fixture,
      source: { kind: "fixture", surfaceKey: options.surfaceKey, label: "Preview · fixtures" },
      error: null,
    }
  )
}

const MEMORY_FIXTURE: ProposedMemoryBundle = {
  content: fixtures.memoryContent,
  events: fixtures.memoryEvents,
  retrievals: fixtures.retrievals,
  lineage: fixtures.memoryLineage,
}

/** The proposed memory contract, resolved once per request for the detail shell. */
export function useProposedMemory(): ProposedMemoryBundle & { status: SurfaceDataStatus; source: SurfaceSource } {
  const resolution = proposed<ProposedMemoryBundle>({
    cacheKey: "memory-detail",
    surfaceKey: "memories",
    fixture: MEMORY_FIXTURE,
    what: "Memory content, events and retrievals",
  })
  return {
    ...(resolution.data ?? MEMORY_FIXTURE),
    status: resolution.status,
    source: resolution.source,
  }
}

/** The same contract for the index preview; a separate key keeps the two reads distinct. */
export function useProposedMemoryIndex(): ProposedMemoryBundle & {
  status: SurfaceDataStatus
  source: SurfaceSource
} {
  const resolution = proposed<ProposedMemoryBundle>({
    cacheKey: "memories-content",
    surfaceKey: "memories",
    fixture: MEMORY_FIXTURE,
    what: "Memory content, events and retrievals",
  })
  return {
    ...(resolution.data ?? MEMORY_FIXTURE),
    status: resolution.status,
    source: resolution.source,
  }
}

/**
 * The proposed contract scoped to the record on screen.
 *
 * The bundle models one memory (`mem_d2f79fa2`). A live read returns a different
 * one, and joining the sample's text, events or retrievals to it would present
 * another record's capture as this record's. The seam cannot know which memory a
 * page is showing, so the page asks here: a bundle that does not name the record
 * yields no content and no rows, and the panel shows only its "Proposed contract"
 * marker. When it does name the record, the bundle is passed through untouched.
 */
export type ProposedMemoryForRecord = {
  /** True only when the proposed contract describes the memory being viewed. */
  matched: boolean
  content: ProposedMemoryContent | null
  events: ProposedMemoryEvent[]
  retrievals: ProposedRetrieval[]
  lineage: ProposedMemoryLineage | null
}

export function proposedMemoryForRecord(
  bundle: ProposedMemoryBundle,
  memoryId: string | null | undefined,
): ProposedMemoryForRecord {
  if (!memoryId || bundle.content.memory_id !== memoryId) {
    return { matched: false, content: null, events: [], retrievals: [], lineage: null }
  }
  return {
    matched: true,
    content: bundle.content,
    events: bundle.events,
    retrievals: bundle.retrievals,
    lineage: bundle.lineage,
  }
}

/** `2 redacted fields`, or null when nothing was redacted. */
export function memoryRedactionNote(content: ProposedMemoryContent): string | null {
  if (content.redactions.length === 0) return null
  const fields = content.redactions.reduce((total, redaction) => total + redaction.count, 0)
  return `${fields} redacted ${fields === 1 ? "field" : "fields"}`
}

/**
 * The readable text, and why it may be absent.
 *
 * Unlike the session transcript, a redacted memory is not withheld: the capture
 * policy redacted specific fields, and the fixture models that as a note beside
 * the stored text rather than as a reason to hide the record. The note travels
 * with the text so a reader is never told a redacted value is intact.
 */
export function readableMemoryText(content: ProposedMemoryContent): {
  text: string | null
  note: string | null
  captured: boolean
} {
  return {
    text: content.content_captured ? content.content : null,
    note: memoryRedactionNote(content),
    captured: content.content_captured,
  }
}

/** One row's proposed content, keyed by the memory id the contract names. */
export function memoryRowContent(bundle: ProposedMemoryBundle): MemoryRowContent {
  const content = bundle.content
  const readable = readableMemoryText(content)
  const events = bundle.events.filter((event) => event.memory_id === content.memory_id)
  const retrievals = bundle.retrievals.filter((retrieval) => retrieval.memory_id === content.memory_id)
  return {
    memoryId: content.memory_id,
    text: readable.text,
    redactionNote: readable.note,
    captured: readable.captured,
    kind: content.kind,
    state: content.state,
    confidence: content.confidence,
    createdAt: content.created_at,
    updatedAt: content.updated_at,
    events,
    retrievalCount: retrievals.length,
    retrievals,
  }
}

export function memoryContentByMemory(bundle: ProposedMemoryBundle): Map<string, MemoryRowContent> {
  const row = memoryRowContent(bundle)
  return new Map([[row.memoryId, row]])
}

/* ------------------------------------------------------------------ */
/* Retrievals                                                          */
/* ------------------------------------------------------------------ */

export type MemoryRetrievalRow = {
  id: string
  memoryId: string
  sessionId: string
  sessionShort: string
  /** The proposed retrieval contract carries no session title. */
  sessionTitle: null
  /** The proposed retrieval contract carries no agent. */
  agentName: null
  turn: number
  turnLabel: string
  score: number
  scoreLabel: string
  injected: boolean
  packedLabel: string
  rank: number
  rankLabel: string
  at: string
  whenLabel: string
  tokens: number
}

function shortMemoryId(value: string): string {
  if (value.length <= 13) return value
  return `${value.slice(0, 8)}…${value.slice(-4)}`
}

export function memoryRetrievalRows(retrievals: ProposedRetrieval[], memoryId: string): MemoryRetrievalRow[] {
  return retrievals
    .filter((retrieval) => retrieval.memory_id === memoryId)
    .sort((left, right) => Date.parse(right.at) - Date.parse(left.at))
    .map((retrieval) => ({
      id: retrieval.retrieval_id,
      memoryId: retrieval.memory_id,
      sessionId: retrieval.session_id,
      sessionShort: shortMemoryId(retrieval.session_id),
      sessionTitle: null,
      agentName: null,
      turn: retrieval.turn_index + 1,
      turnLabel: `T${retrieval.turn_index + 1}`,
      score: retrieval.score,
      scoreLabel: retrieval.score.toFixed(2),
      injected: retrieval.injected,
      packedLabel: retrieval.injected ? "yes" : "no (budget)",
      rank: retrieval.rank,
      rankLabel: `#${retrieval.rank}`,
      at: retrieval.at,
      whenLabel: formatGovernClock(retrieval.at).replace(" UTC", ""),
      tokens: retrieval.tokens,
    }))
}

export type RetrievalSeries = {
  /** One bucket per day, oldest first. */
  buckets: { at: string; label: string; count: number }[]
  bars: number[]
  from: string
  to: string
  total: number
  sessions: number
  maximum: number
  days: number
}

const DAY_MS = 24 * 60 * 60 * 1000

/**
 * Retrievals per day over a fixed trailing window.
 *
 * The window ends at the newest retrieval the proposed contract holds, not at the
 * wall clock, so server and browser draw the same chart. A day with no retrieval
 * is a zero bar, not a gap.
 */
export function retrievalSeries(retrievals: ProposedRetrieval[], memoryId: string, days = 30): RetrievalSeries {
  const scoped = retrievals.filter((retrieval) => retrieval.memory_id === memoryId)
  const times = scoped.map((retrieval) => Date.parse(retrieval.at)).filter((value) => Number.isFinite(value))
  if (times.length === 0) {
    // No retrieval to anchor the window; an empty series is a fact, not a
    // wall-clock window the server and the browser would disagree about.
    return { buckets: [], bars: [], from: "", to: "", total: 0, sessions: 0, maximum: 0, days }
  }
  const end = Math.max(...times)
  const endDay = new Date(end)
  endDay.setUTCHours(0, 0, 0, 0)
  const buckets: RetrievalSeries["buckets"] = []
  for (let offset = days - 1; offset >= 0; offset -= 1) {
    const at = new Date(endDay.getTime() - offset * DAY_MS)
    buckets.push({ at: at.toISOString(), label: formatGovernShortDate(at.toISOString()), count: 0 })
  }
  const index = new Map(buckets.map((bucket) => [bucket.at.slice(0, 10), bucket]))
  const from = Date.parse(buckets[0]?.at ?? new Date(end).toISOString())
  const to = Date.parse(buckets[buckets.length - 1]!.at) + DAY_MS - 1
  for (const retrieval of scoped) {
    const time = Date.parse(retrieval.at)
    if (!Number.isFinite(time) || time < from || time > to) continue
    const bucket = index.get(new Date(time).toISOString().slice(0, 10))
    if (bucket) bucket.count += 1
  }
  const sessions = new Set(scoped.map((retrieval) => retrieval.session_id)).size
  return {
    buckets,
    bars: buckets.map((bucket) => bucket.count),
    from: new Date(from).toISOString(),
    to: new Date(to).toISOString(),
    total: buckets.reduce((sum, bucket) => sum + bucket.count, 0),
    sessions,
    maximum: buckets.reduce((peak, bucket) => Math.max(peak, bucket.count), 0),
    days,
  }
}

/* ------------------------------------------------------------------ */
/* Ranges                                                              */
/* ------------------------------------------------------------------ */

export const MEMORY_PRESET_DURATIONS_MS: Record<MemoryRangePreset, number> = {
  "15m": 15 * 60_000,
  "1h": 60 * 60_000,
  "24h": 24 * 60 * 60_000,
  "7d": 7 * 24 * 60 * 60_000,
  "30d": 30 * 24 * 60 * 60_000,
}

/**
 * Resolve a preset to explicit bounds.
 *
 * The reference is the newest `created_at` on the page, not the wall clock: the
 * read carries no server-side window, so a preset can only mean "the last N
 * before the newest row I loaded". That keeps server and browser identical and
 * makes the filter reproducible from the URL.
 */
export function presetWindow(
  latestCreated: string | null,
  preset: MemoryRangePreset,
): { from: string; to: string } | null {
  if (!latestCreated) return null
  const end = Date.parse(latestCreated)
  if (!Number.isFinite(end)) return null
  return { from: new Date(end - MEMORY_PRESET_DURATIONS_MS[preset]).toISOString(), to: new Date(end).toISOString() }
}

const PRESET_LABELS: Record<string, string> = {
  "15m": "Last 15 min",
  "1h": "Last 1 h",
  "24h": "Last 24 h",
  "7d": "Last 7 d",
  "30d": "Last 30 d",
}

export function rangeLabel(range: { preset: string | null; from: string | null; to: string | null }): string {
  if (!range.preset && !range.from && !range.to) return "All time"
  if (range.preset && !range.from && !range.to) return PRESET_LABELS[range.preset] ?? range.preset
  return "Custom range"
}
