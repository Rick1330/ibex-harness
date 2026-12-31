import { resolveSurfaceResult, type SurfaceDataStatus, type SurfaceResolution, type SurfaceSource } from "@/lib/surface-data"
import { formatGovernNumber } from "@/lib/govern-format"
import { pointStatus, type PointStatus } from "@/lib/point-status"
import { hasRetentionGap } from "@/lib/retention"
import { bucketRangeLabel } from "@/lib/timeseries-buckets"
import type { OperatorTimeseries, OperatorTimeseriesPoint } from "~~/shared/operator/contracts"
import type { ProposedConversation } from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"
import { useLiveTimeseries, type TimeseriesWindow } from "@/lib/timeseries-read"
import type { SessionRangePreset, SessionRowContent } from "@/lib/session-view"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The Sessions page's content and time series.
 *
 * `operator.sessions.read.v1` is a live surface, but it is metadata-only: it
 * carries no message text, no tool names and no memory activity. Those are
 * modelled by `app/lib/v2-contracts` and have no served route, so they are
 * **design-only sub-contracts of a live surface**. This module hands them to
 * the page through the seam's pure resolver with `availability: "preview"`, which
 * is the one thing that makes `resolveSurfaceResult` return a labelled fixture
 * instead of reading live. The result is always reported as `fixture`, and the
 * page renders "Proposed contract" next to it — never "Live".
 *
 * The sessions-over-time chart is different: `operator.timeseries.read.v1` does
 * serve it, so it reads live through the seam. A failed read is `unavailable`
 * with no data, and the chart renders the refusal rather than a fixture.
 *
 * The seam's registry rule is preserved in the other direction: a preview
 * *surface* still cannot be promoted to live, and a live surface read never falls
 * back to these fixtures. A failed session read renders no rows, so no content is
 * joined and nothing here can appear.
 */

function proposed<T>(options: {
  cacheKey: string
  surfaceKey: SurfaceKey
  fixture: T
  what: string
}): SurfaceResolution<T> {
  // `useAsyncData` needs one value per key; the resolver is synchronous for a
  // preview availability, so this is a hydration-stable resolve, not a fetch.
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

/** The proposed conversation, resolved once per request. */
export function useProposedConversation(): {
  data: ProposedConversation
  status: SurfaceDataStatus
  source: SurfaceSource
} {
  const resolution = proposed<ProposedConversation>({
    cacheKey: "sessions-conversation",
    surfaceKey: "sessions",
    fixture: fixtures.conversation,
    what: "Conversation content",
  })
  return {
    data: (resolution.data ?? fixtures.conversation) as ProposedConversation,
    status: resolution.status,
    source: resolution.source,
  }
}

type ConversationMessage = ProposedConversation["turns"][number]["messages"][number]

/**
 * Message text is only readable when it was captured **and** carries no redacted
 * field. A redacted message is shown as a field count, never with the redacted
 * value: the fixture's second user message contains an email address and a street
 * address, and the console does not render either.
 */
function readableContent(message: ConversationMessage): string | null {
  if (!message.content_captured) return null
  if (message.redactions.length > 0) return null
  return message.content
}

function redactionNote(message: ConversationMessage): string | null {
  if (message.redactions.length === 0) return null
  const fields = message.redactions.reduce((total, redaction) => total + redaction.count, 0)
  return `${fields} redacted ${fields === 1 ? "field" : "fields"}`
}

function firstUserMessage(conversation: ProposedConversation): SessionRowContent["firstUserMessage"] {
  for (const turn of conversation.turns) {
    for (const message of turn.messages) {
      if (message.role !== "user") continue
      return {
        content: readableContent(message) ?? redactionNote(message) ?? "Content was not captured",
        at: message.created_at,
        redacted: message.redactions.length > 0,
      }
    }
  }
  return null
}

function lastAssistantMessage(conversation: ProposedConversation): SessionRowContent["lastAssistantMessage"] {
  const turns = [...conversation.turns].reverse()
  for (const turn of turns) {
    const messages = [...turn.messages].reverse()
    for (const message of messages) {
      if (message.role !== "assistant") continue
      return {
        content: readableContent(message) ?? redactionNote(message) ?? "Content was not captured",
        at: message.created_at,
        redacted: message.redactions.length > 0,
      }
    }
  }
  return null
}

/**
 * Derive the list and preview fields from the proposed conversation.
 *
 * Nothing is synthesised: the title is the first captured user message, the
 * snippet is the last captured assistant message, the tools are the names the
 * transcript records, and the recall count is the number of retrieval references.
 */
export function conversationContent(conversation: ProposedConversation): SessionRowContent {
  const tools: string[] = []
  const recalls: SessionRowContent["recalls"] = []
  const calls: SessionRowContent["calls"] = []
  for (const turn of conversation.turns) {
    for (const retrieval of turn.retrievals) {
      recalls.push({
        turnIndex: turn.index,
        memoryId: retrieval.memory_id,
        rank: retrieval.rank,
        injected: retrieval.injected,
      })
    }
    for (const call of turn.tool_calls) {
      if (!tools.includes(call.name)) tools.push(call.name)
      calls.push({ turnIndex: turn.index, name: call.name, status: call.status })
    }
  }
  const first = firstUserMessage(conversation)
  const last = lastAssistantMessage(conversation)
  return {
    sessionId: conversation.session_id,
    title: first?.content ?? "No captured user message",
    snippet: last?.content ?? null,
    tools,
    recalledCount: recalls.length,
    recalls,
    calls,
    firstUserMessage: first,
    lastAssistantMessage: last,
    contentMode: conversation.content_mode,
    audited: conversation.capture_audited,
  }
}

export function contentBySession(conversation: ProposedConversation): Map<string, SessionRowContent> {
  return new Map([[conversation.session_id, conversationContent(conversation)]])
}

/* ------------------------------------------------------------------ */
/* Sessions over time                                                  */
/* ------------------------------------------------------------------ */

export type SessionBucket = {
  at: string
  value: number
  /** The API's raw flag: false when the bucket was clipped or had not elapsed. */
  complete: boolean
  /** False when the bucket predates `covers_from`; it is a gap, not a zero. */
  covered: boolean
  /** The two meanings `complete: false` collapses, derived from `observedAt`. */
  status: PointStatus
}

export type SessionSeries = {
  buckets: SessionBucket[]
  from: string
  to: string
  /** When the API observed the series; the reference for `still-open`. */
  observedAt: string
  maximum: number
  bucket: string
  sampled: boolean
  sampleReason: string | null
  coversFrom: string | null
  /** The point where a degraded store ended the series, when one is declared. */
  endsAt: string | null
}

function byAt(series: OperatorTimeseries, key: string): Map<string, OperatorTimeseriesPoint> {
  const found = series.series.find((entry) => entry.key === key)
  return new Map((found?.points ?? []).map((point) => [point.at, point]))
}

/**
 * Fold the live `sessions` series into one bar per bucket.
 *
 * This plots sessions, which is what the panel has always been titled. The
 * previous fixture summed `runs` (one provider request each) under a "Sessions"
 * label, so the chart overstated sessions and no reader could tell.
 */
export function sessionSeries(timeseries: OperatorTimeseries): SessionSeries {
  const sessions = byAt(timeseries, "sessions")
  const found = timeseries.series.find((entry) => entry.key === "sessions")
  const coversFrom = found?.covers_from ?? null
  const coversFromMs = coversFrom ? Date.parse(coversFrom) : Number.NEGATIVE_INFINITY
  const statusContext = { bucket: timeseries.bucket, observedAt: timeseries.observed_at, coversFrom }
  const at = [...sessions.keys()].sort((left, right) => Date.parse(left) - Date.parse(right))
  const buckets = at.map((stamp) => {
    const covered = Date.parse(stamp) >= coversFromMs
    const complete = sessions.get(stamp)?.complete ?? true
    return {
      at: stamp,
      value: covered ? (sessions.get(stamp)?.value ?? 0) : 0,
      complete,
      covered,
      status: pointStatus({ at: stamp, complete }, statusContext),
    }
  })
  const last = buckets[buckets.length - 1]
  return {
    buckets,
    from: timeseries.from,
    to: timeseries.to,
    observedAt: timeseries.observed_at,
    maximum: buckets.reduce((peak, bucket) => Math.max(peak, bucket.value), 0),
    bucket: timeseries.bucket,
    sampled: timeseries.sampled,
    sampleReason: timeseries.sample_reason,
    coversFrom,
    endsAt: last?.status === "still-open" ? last.at : null,
  }
}

export type LiveSessionSeries = {
  series: SessionSeries | null
  status: SurfaceDataStatus
  pending: boolean
  reason: string | null
  source: SurfaceSource
  refresh: () => Promise<void>
}

/**
 * The chart's text alternative.
 *
 * Each bucket counts distinct sessions *within that bucket*, so summing the bars
 * counts one session once per bucket it was active in. The summary therefore
 * says "counted across buckets, not distinct sessions" instead of announcing a
 * window total the data cannot produce.
 */
/** One bucket's aria-live inspection text for the sessions chart. */
export function sessionBucketReadout(bucket: SessionBucket | null, bucketSize: string): string {
  if (!bucket) return "Select a bucket to inspect · use Left and Right arrow keys"
  const range = bucketRangeLabel(bucket.at, bucketSize)
  if (!bucket.covered) return `${range} · gap before retention`
  const sessions = `${formatGovernNumber(bucket.value)} session${bucket.value === 1 ? "" : "s"}`
  if (bucket.status === "still-open") return `${range} · ${sessions} · still open`
  if (bucket.status === "partial") return `${range} · ${sessions} · partial bucket`
  return `${range} · ${sessions} · covered`
}

export function sessionSeriesSummary(series: SessionSeries): string {
  const counted = series.buckets.reduce((sum, bucket) => sum + bucket.value, 0)
  const open = series.buckets.find((bucket) => bucket.status === "still-open")
  const partial = series.buckets.find((bucket) => bucket.covered && bucket.status === "partial")
  const openClause = open ? ` The bucket at ${open.at} is still open.` : ""
  const partialClause = partial ? ` The bucket at ${partial.at} is partial.` : ""
  const gap =
    series.coversFrom && hasRetentionGap(series, series.buckets)
      ? ` Retention begins at ${series.coversFrom}; earlier buckets are a gap, not zero sessions.`
      : ""
  return `Sessions per ${series.bucket} from ${series.from} to ${series.to}: peak ${series.maximum} per bucket; ${counted} counted across buckets, not distinct sessions.${openClause}${partialClause}${gap}`
}

/** One live sessions read, resolved through the seam; null data is a refusal, not a fixture. */
export function useLiveSessionSeries(options: {
  cacheKey: string
  window?: () => TimeseriesWindow | null
}): LiveSessionSeries {
  const read = useLiveTimeseries({
    cacheKey: options.cacheKey,
    surfaceKey: "sessions",
    metric: "sessions",
    window: options.window,
  })

  return {
    get series(): SessionSeries | null {
      return read.data ? sessionSeries(read.data) : null
    },
    get status(): SurfaceDataStatus {
      return read.status
    },
    get pending(): boolean {
      return read.pending
    },
    get reason(): string | null {
      return read.reason
    },
    get source(): SurfaceSource {
      return read.source
    },
    refresh: read.refresh,
  }
}

export const SESSION_PRESET_DURATIONS_MS: Record<SessionRangePreset, number> = {
  "15m": 15 * 60_000,
  "1h": 60 * 60_000,
  "24h": 24 * 60 * 60_000,
  "7d": 7 * 24 * 60 * 60_000,
  "30d": 30 * 24 * 60 * 60_000,
}

/**
 * Resolve a preset to explicit bounds.
 *
 * The reference is the newest activity on the page, not the wall clock: the read
 * carries no server-side window, so a preset can only mean "the last N before the
 * newest row I loaded". That keeps server and browser identical and makes the
 * filter reproducible from the URL.
 */
export function presetWindow(
  latestActivity: string | null,
  preset: SessionRangePreset,
): { from: string; to: string } | null {
  if (!latestActivity) return null
  const end = Date.parse(latestActivity)
  if (!Number.isFinite(end)) return null
  return { from: new Date(end - SESSION_PRESET_DURATIONS_MS[preset]).toISOString(), to: new Date(end).toISOString() }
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
