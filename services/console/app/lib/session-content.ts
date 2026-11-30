import { resolveSurfaceResult, type SurfaceDataStatus, type SurfaceResolution, type SurfaceSource } from "@/lib/surface-data"
import type { ProposedConversation, ProposedSeriesPoint, ProposedTimeseries } from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"
import type { SessionRangePreset, SessionRowContent } from "@/lib/session-view"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The proposed-contract half of the Sessions page (plan D1/D2).
 *
 * `operator.sessions.read.v1` is a live surface, but it is metadata-only: it
 * carries no message text, no tool names, no memory activity and no timeseries.
 * Those are modelled by `app/lib/v2-contracts` and have no served route, so they
 * are **design-only sub-contracts of a live surface**. This module hands them to
 * the page through the seam's pure resolver with `availability: "preview"`, which
 * is the one thing that makes `resolveSurfaceResult` return a labelled fixture
 * instead of reading live. The result is always reported as `fixture`, and the
 * page renders "Proposed contract" next to it — never "Live".
 *
 * The seam's registry rule is preserved in the other direction: a preview
 * *surface* still cannot be promoted to live, and a live surface read never falls
 * back to these fixtures. A failed session read renders no rows, so no content is
 * joined and nothing here can appear.
 *
 * This is the only module that imports `app/lib/v2-fixtures` for the Sessions
 * page; components receive plain view data.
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

/** The proposed sessions-over-time series, resolved once per request. */
export function useProposedTimeseries(): {
  data: ProposedTimeseries
  status: SurfaceDataStatus
  source: SurfaceSource
} {
  const resolution = proposed<ProposedTimeseries>({
    cacheKey: "sessions-timeseries",
    surfaceKey: "sessions",
    fixture: fixtures.sessionsTimeseries,
    what: "The sessions timeseries",
  })
  return {
    data: (resolution.data ?? fixtures.sessionsTimeseries) as ProposedTimeseries,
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
  ok: number
  error: number
  total: number
  complete: boolean
}

export type SessionSeries = {
  buckets: SessionBucket[]
  from: string
  to: string
  maximum: number
  bucket: string
  sampled: boolean
  /** The point where a degraded store ended the series, when one is declared. */
  endsAt: string | null
}

function byAt(series: ProposedTimeseries, key: string): Map<string, ProposedSeriesPoint> {
  const found = series.series.find((entry) => entry.key === key)
  return new Map((found?.points ?? []).map((point) => [point.at, point]))
}

/**
 * Fold the proposed series into one bar per bucket: sessions (ok) plus errored.
 * The last bucket is incomplete when the contract says so, and the chart labels
 * that rather than drawing a drop as a real decline.
 */
export function sessionSeries(timeseries: ProposedTimeseries): SessionSeries {
  const runs = byAt(timeseries, "runs")
  const errors = byAt(timeseries, "errors")
  const at = [...runs.keys()].sort((left, right) => Date.parse(left) - Date.parse(right))
  const buckets = at.map((stamp) => {
    const total = runs.get(stamp)?.value ?? 0
    const error = Math.min(errors.get(stamp)?.value ?? 0, total)
    return {
      at: stamp,
      total,
      error,
      ok: Math.max(0, total - error),
      complete: runs.get(stamp)?.complete ?? true,
    }
  })
  const maximum = buckets.reduce((peak, bucket) => Math.max(peak, bucket.total), 0)
  const series = timeseries.series.find((entry) => entry.key === "runs")
  return {
    buckets,
    from: timeseries.from,
    to: timeseries.to,
    maximum,
    bucket: series?.bucket ?? "1h",
    sampled: timeseries.sampled,
    endsAt: buckets.length > 0 && !buckets[buckets.length - 1]!.complete ? buckets[buckets.length - 1]!.at : null,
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
