import { formatGovernNumber } from "@/lib/govern-format"
import { safeSessionReturn } from "@/lib/return-to"
import { describeSessionReadFailure, type SessionReadFailure } from "@/lib/session-read"
import { compactCount } from "@/lib/session-view"
import { formatSessionLatency, shortId } from "@/lib/session-list"
import {
  resolveSurfaceResult,
  type SurfaceDataStatus,
  type SurfaceResolution,
  type SurfaceSource,
} from "@/lib/surface-data"
import type {
  ProposedConversation,
  ProposedConversationMessage,
  ProposedConversationTurn,
  ProposedMemoryContent,
  ProposedMemoryEvent,
  ProposedRetrieval,
} from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"
import type { OperatorSessionRecordDetail, OperatorSessionTurn } from "~~/shared/operator/contracts"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * View model for the session detail shell and its five tabs (boards 15–19).
 *
 * Two layers, kept apart on purpose:
 *
 * - **live** — `operator.sessions.read.v1` (`/api/operator/sessions/:id`) carries
 *   the session record and its per-turn ledger: turns, tokens, latency, request
 *   ids, capture completeness and the evidence trace of each turn. Everything a
 *   tab states about *this* session is derived from those fields only.
 * - **proposed** — the transcript, the recall list, the memory activity and the
 *   per-turn memory writes have a typed proposed contract
 *   (`app/lib/v2-contracts`) and no served route. They reach the page through the
 *   seam with `availability: "preview"`, so the resolution is always reported as
 *   `fixture`, and every panel that renders one carries the design's own
 *   "Proposed contract" chip.
 *
 * The two layers can describe different sessions: the fixture conversation is a
 * labelled fixture for a reserved session, and a live read returns a real one.
 * `proposedMismatch` states that difference instead of letting a reader assume
 * the transcript is this session's capture.
 */

/**
 * The memory vocabulary, taken from the proposed contract's own objects.
 *
 * `z.enum` is a value and a type of the same name would be ambiguous, so each
 * name is derived from the field that carries it.
 */
type MemoryEventType = ProposedMemoryEvent["type"]
type MemoryKind = ProposedMemoryContent["kind"]
type MemoryState = ProposedMemoryContent["state"]

export type SessionTabId = "conversation" | "timeline" | "memories" | "evidence" | "raw"

export const SESSION_TABS: { id: SessionTabId; label: string; segment: string }[] = [
  { id: "conversation", label: "Conversation", segment: "" },
  { id: "timeline", label: "Timeline", segment: "timeline" },
  { id: "memories", label: "Memories", segment: "memories" },
  { id: "evidence", label: "Evidence", segment: "evidence" },
  { id: "raw", label: "Raw", segment: "raw" },
]

/** The tab a nested route renders, read from the path so the links and the page agree. */
export function sessionTabFromPath(path: string): SessionTabId {
  const segments = path.split("/").filter(Boolean)
  const segment = segments.length > 2 ? segments[2] : ""
  return SESSION_TABS.find((tab) => tab.segment === segment)?.id ?? "conversation"
}

/**
 * The route for one tab, carrying the list this session was opened from.
 *
 * The back link has to survive a tab change, so `return` travels with every tab
 * href and is re-encoded once, not nested inside the previous one.
 */
export function sessionTabHrefs(sessionId: string, returnTo: string | null): Record<SessionTabId, string> {
  const base = `/sessions/${encodeURIComponent(sessionId)}`
  // The list path is only carried when it says something the default does not:
  // `/sessions` is where the back link goes anyway.
  const carries = returnTo !== null && returnTo !== "" && returnTo !== "/sessions" && returnTo !== base
  const suffix = carries ? `?return=${encodeURIComponent(returnTo)}` : ""
  return {
    conversation: `${base}${suffix}`,
    timeline: `${base}/timeline${suffix}`,
    memories: `${base}/memories${suffix}`,
    evidence: `${base}/evidence${suffix}`,
    raw: `${base}/raw${suffix}`,
  }
}

/* ------------------------------------------------------------------ */
/* Header                                                              */
/* ------------------------------------------------------------------ */

/** Why the board's `1 of 2,931` cannot be filled from this read. */
export const SESSION_POSITION_SOURCE = "operator.sessions.read.v1"
export const SESSION_POSITION_REASON = "position in the list is not in this contract"

/** Why `[` and `]` cannot move to a neighbouring session. */
export const SESSION_NEIGHBOUR_REASON = "neighbouring sessions are not in this contract"

export type SessionHeaderChip = {
  key: string
  value: string
  mono: boolean
  title?: string
}

/** `39,936 / 9,425` — the input / output pair the contract stores separately. */
export function sessionTokensLabel(session: Pick<OperatorSessionRecordDetail, "total_input_tokens" | "total_output_tokens">): string {
  return `${formatGovernNumber(session.total_input_tokens)} / ${formatGovernNumber(session.total_output_tokens)}`
}

export function sessionTurnsLabel(turnCount: number): string {
  return `${formatGovernNumber(turnCount)} ${turnCount === 1 ? "turn" : "turns"}`
}

/**
 * The identity chips under the title.
 *
 * Every value is a field `operator.sessions.read.v1` returns. The board's user
 * chip (`u_4f2a…91`) has no field, so it is rendered separately as a not-exposed
 * marker rather than a truncated id.
 */
export function sessionHeaderChips(session: OperatorSessionRecordDetail): SessionHeaderChip[] {
  const chips: SessionHeaderChip[] = []
  if (session.external_id) {
    chips.push({ key: "external", value: session.external_id, mono: true, title: "External id" })
  }
  chips.push({ key: "session", value: shortId(session.id), mono: true, title: session.id })
  chips.push({ key: "model", value: `${session.model} · ${session.provider}`, mono: false })
  chips.push({ key: "turns", value: sessionTurnsLabel(session.turn_count), mono: false })
  const tokens = session.total_input_tokens + session.total_output_tokens
  chips.push({ key: "tokens", value: `${compactCount(tokens)} tokens`, mono: false, title: sessionTokensLabel(session) })
  chips.push({ key: "latency", value: formatSessionLatency(session.total_latency_ms), mono: false, title: "Sum of the recorded turn latencies" })
  return chips
}

/* ------------------------------------------------------------------ */
/* Proposed contract reads                                             */
/* ------------------------------------------------------------------ */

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

export type ProposedSessionMemory = {
  content: ProposedMemoryContent
  events: ProposedMemoryEvent[]
  retrievals: ProposedRetrieval[]
  status: SurfaceDataStatus
  source: SurfaceSource
}

/**
 * The proposed memory contract: content, activity events and retrieval list.
 *
 * These are design-only sub-contracts of the live `sessions` surface. They are
 * resolved once per request through the seam and always reported as `fixture`.
 */
export function useProposedSessionMemory(): ProposedSessionMemory {
  const resolution = proposed<{
    content: ProposedMemoryContent
    events: ProposedMemoryEvent[]
    retrievals: ProposedRetrieval[]
  }>({
    cacheKey: "session-detail-memory",
    surfaceKey: "sessions",
    fixture: {
      content: fixtures.memoryContent,
      events: fixtures.memoryEvents,
      retrievals: fixtures.retrievals,
    },
    what: "Memory activity",
  })
  return {
    content: resolution.data?.content ?? fixtures.memoryContent,
    events: resolution.data?.events ?? fixtures.memoryEvents,
    retrievals: resolution.data?.retrievals ?? fixtures.retrievals,
    status: resolution.status,
    source: resolution.source,
  }
}

/**
 * What to say when the proposed conversation is not this session's record.
 *
 * The seam reports the fixture as a fixture. That is not the same claim as "this
 * session's capture", so the page states both facts when the ids differ.
 */
export function proposedMismatch(conversation: ProposedConversation, sessionId: string): string | null {
  if (conversation.session_id === sessionId) return null
  return `No route serves this session's message content. The transcript below is the labelled fixture for the proposed conversation contract (session ${shortId(conversation.session_id)}), not a capture of ${shortId(sessionId)}.`
}

/**
 * The entity `h1`.
 *
 * The conversation title is proposed contract text, so it is only the session's
 * title when the proposed contract **is** this session's record. A live session
 * the proposed fixture does not cover keeps its own identity: a fixture title
 * must never be printed as a real record's name. Raw always shows the served id,
 * which is the record itself.
 */
export function sessionDetailTitle(options: {
  tab: SessionTabId
  sessionId: string
  conversationSessionId: string
  proposedTitle: string
}): string {
  if (options.tab === "raw") return options.sessionId
  if (options.conversationSessionId !== options.sessionId) return `Session ${shortId(options.sessionId)}`
  return options.proposedTitle
}

/** The same statement for the proposed memory contract. */
export function memoryMismatch(conversationSession: string, sessionId: string): string | null {
  if (conversationSession === sessionId) return null
  return `The proposed memory contract is a labelled fixture (session ${shortId(conversationSession)}). It is not a record of ${shortId(sessionId)}.`
}

/**
 * Where the Timeline's "directive" row links.
 *
 * The session pins a directive **version** id (`directive_version_id`), while
 * `/directives/:directiveId` looks up `directives.id` — the owning directive.
 * No served contract maps one to the other: the versions contract identifies a
 * version by number, digest prefix and size only, and the session's own contract
 * carries no directive id. Linking the version id therefore lands on a route
 * that cannot find it.
 *
 * A pinned session instead links to its agent's Directive tab. The session names
 * its `agent_id`, the tab is keyed by the same id (`/agents/:id/directive`), and
 * the tab reads that agent's directive through `operator.directives.read.v1`, so
 * the link is scoped and resolves. An unpinned session keeps the index.
 */
export function relatedDirectiveHref(
  session: Pick<OperatorSessionRecordDetail, "agent_id" | "directive_version_id">,
): string {
  if (!session.directive_version_id) return "/directives"
  return `/agents/${encodeURIComponent(session.agent_id)}/directive`
}

/* ------------------------------------------------------------------ */
/* Conversation: transcript                                            */
/* ------------------------------------------------------------------ */

export type TranscriptMessage = {
  id: string
  role: ProposedConversationMessage["role"]
  at: string
  tokens: number
  /** The captured text, or null when the capture policy did not store it. */
  content: string | null
  /** Why `content` is null. */
  withheld: string | null
}

export type TranscriptRecall = {
  memoryId: string
  rank: number
  score: number
  injected: boolean
  /** The proposed memory text for this id, when the proposed contract has it. */
  text: string | null
}

export type TranscriptToolCall = {
  id: string
  name: string
  status: "ok" | "error"
  durationMs: number
  durationLabel: string
}

export type TranscriptWrite = {
  id: string
  type: MemoryEventType
  memoryId: string
  text: string | null
  note: string | null
  at: string
  confidence: number | null
}

export type TranscriptTurn = {
  id: string
  /** 1-based number, the label the board prints (`TURN 1`). */
  number: number
  index: number
  status: ProposedConversationTurn["status"]
  startedAt: string
  latencyMs: number
  latencyLabel: string
  promptMessages: TranscriptMessage[]
  replyMessages: TranscriptMessage[]
  recalls: TranscriptRecall[]
  tools: TranscriptToolCall[]
  writes: TranscriptWrite[]
  runId: string | null
}

export type ProposedMemoryLookup = {
  content: ProposedMemoryContent | null
  events: ProposedMemoryEvent[]
}

function withheldReason(message: ProposedConversationMessage): string | null {
  if (!message.content_captured) return "not captured (metadata only)"
  if (message.redactions.length > 0) {
    const fields = message.redactions.reduce((total, redaction) => total + redaction.count, 0)
    return `${fields} redacted ${fields === 1 ? "field" : "fields"} withheld`
  }
  return null
}

function toTranscriptMessage(message: ProposedConversationMessage): TranscriptMessage {
  const withheld = withheldReason(message)
  return {
    id: message.message_id,
    role: message.role,
    at: message.created_at,
    tokens: message.token_count,
    // A redacted message is never rendered with the redacted value in place: the
    // capture policy removed it, so the console shows the count, not the text.
    content: withheld === null ? message.content : null,
    withheld,
  }
}

function memoryText(memory: ProposedMemoryLookup, memoryId: string): string | null {
  const content = memory.content
  if (!content || content.memory_id !== memoryId) return null
  if (!content.content_captured) return null
  return content.content
}

function memoryConfidence(memory: ProposedMemoryLookup, memoryId: string): number | null {
  const content = memory.content
  return content && content.memory_id === memoryId ? content.confidence : null
}

const WRITE_TYPES: MemoryEventType[] = ["inserted", "updated", "merged"]

function writesForTurn(turn: ProposedConversationTurn, memory: ProposedMemoryLookup): TranscriptWrite[] {
  if (!turn.run_id) return []
  return memory.events
    .filter((event) => event.origin_run_id === turn.run_id && WRITE_TYPES.includes(event.type))
    .map((event) => ({
      id: event.event_id,
      type: event.type,
      memoryId: event.memory_id,
      text: memoryText(memory, event.memory_id),
      note: event.note,
      at: event.at,
      confidence: memoryConfidence(memory, event.memory_id),
    }))
}

function toTranscriptTurn(turn: ProposedConversationTurn, memory: ProposedMemoryLookup): TranscriptTurn {
  const messages = turn.messages.map(toTranscriptMessage)
  return {
    id: turn.turn_id,
    number: turn.index + 1,
    index: turn.index,
    status: turn.status,
    startedAt: turn.started_at,
    latencyMs: turn.latency_ms,
    latencyLabel: formatSessionLatency(turn.latency_ms),
    promptMessages: messages.filter((message) => message.role === "user" || message.role === "system"),
    replyMessages: messages.filter((message) => message.role === "assistant" || message.role === "tool"),
    recalls: turn.retrievals.map((retrieval) => ({
      memoryId: retrieval.memory_id,
      rank: retrieval.rank,
      score: retrieval.score,
      injected: retrieval.injected,
      text: memoryText(memory, retrieval.memory_id),
    })),
    tools: turn.tool_calls.map((call) => ({
      id: call.tool_call_id,
      name: call.name,
      status: call.status,
      durationMs: call.duration_ms,
      durationLabel: formatSessionLatency(call.duration_ms),
    })),
    writes: writesForTurn(turn, memory),
    runId: turn.run_id,
  }
}

export function transcriptTurns(conversation: ProposedConversation, memory: ProposedMemoryLookup): TranscriptTurn[] {
  return conversation.turns.map((turn) => toTranscriptTurn(turn, memory))
}

/**
 * The short operation label for a turn-step button.
 *
 * The transcript turn carries tool calls and memory writes, not the demo's
 * `operation` string. A turn's first tool names the operation; a turn with no
 * tool falls back to `Message`, mirroring the demo's `none` case. The demo splits
 * an operation at ` · `, so only the leading part is used here too.
 */
export function turnStepLabel(turn: TranscriptTurn): string {
  const name = turn.tools[0]?.name.trim()
  if (!name) return "Message"
  return name.split(" · ")[0] || "Message"
}

/**
 * The transcript's totals, for the `Show` toolbar.
 *
 * Every count is the length of a list the proposed contract carries. The board's
 * "of 12 candidates" has no field (the contract lists what was retrieved, not the
 * candidate set), so no candidate total is claimed.
 */
export type TranscriptTotals = {
  turns: number
  messages: number
  recalls: number
  injected: number
  tools: number
  writes: number
  withEvidence: number
  errors: number
}

export function transcriptTotals(turns: TranscriptTurn[]): TranscriptTotals {
  const totals: TranscriptTotals = { turns: turns.length, messages: 0, recalls: 0, injected: 0, tools: 0, writes: 0, withEvidence: 0, errors: 0 }
  for (const turn of turns) {
    totals.messages += turn.promptMessages.length + turn.replyMessages.length
    totals.recalls += turn.recalls.length
    totals.injected += turn.recalls.filter((recall) => recall.injected).length
    totals.tools += turn.tools.length
    totals.writes += turn.writes.length
    if (turn.runId) totals.withEvidence += 1
    totals.errors += turn.tools.filter((call) => call.status === "error").length + (turn.status === "errored" ? 1 : 0)
  }
  return totals
}

/** Case-insensitive match over the text the page is allowed to render. */
export function turnMatches(turn: TranscriptTurn, needle: string): boolean {
  const value = needle.trim().toLowerCase()
  if (!value) return true
  const text = [
    ...turn.promptMessages,
    ...turn.replyMessages,
  ]
    .map((message) => message.content ?? "")
    .join(" ")
    .toLowerCase()
  const tools = turn.tools.map((call) => call.name.toLowerCase()).join(" ")
  const memories = turn.recalls.map((recall) => recall.text ?? "").join(" ").toLowerCase()
  return `${text} ${tools} ${memories}`.includes(value)
}

/* ------------------------------------------------------------------ */
/* Timeline: lanes                                                     */
/* ------------------------------------------------------------------ */

export type LaneTone = "neutral" | "memory" | "tool" | "llm" | "factual" | "ok" | "info"

export type LaneCell = {
  primary: string
  secondary: string | null
  tone: LaneTone
  /** True when the proposed contract has no field for this cell. */
  missing: boolean
}

export type LaneId = "recall" | "pack" | "model" | "tools" | "extraction" | "evidence"

export type LaneRow = {
  id: LaneId
  label: string
  /** The lane's one hue, used for its label marker and its cell edge. */
  tone: LaneTone
  cells: LaneCell[]
}

export type TurnColumn = {
  id: string
  number: number
  at: string
  latencyMs: number
  latencyLabel: string
  /** Share of the slowest turn in this session, for the time-proportional bar. */
  percent: number
}

export function turnColumns(conversation: ProposedConversation): TurnColumn[] {
  const turns = conversation.turns
  const slowest = turns.reduce((peak, turn) => Math.max(peak, turn.latency_ms), 0)
  return turns.map((turn) => ({
    id: turn.turn_id,
    number: turn.index + 1,
    at: turn.started_at,
    latencyMs: turn.latency_ms,
    latencyLabel: formatSessionLatency(turn.latency_ms),
    percent: slowest > 0 ? Math.max(2, Math.round((turn.latency_ms / slowest) * 100)) : 0,
  }))
}

function missingCell(): LaneCell {
  return { primary: "—", secondary: null, tone: "neutral", missing: true }
}

function packedTokens(turn: ProposedConversationTurn): number {
  return turn.messages.reduce((total, message) => total + message.token_count, 0)
}

function writesByRun(memory: ProposedMemoryLookup): Map<string, ProposedMemoryEvent[]> {
  const index = new Map<string, ProposedMemoryEvent[]>()
  for (const event of memory.events) {
    if (!event.origin_run_id || !WRITE_TYPES.includes(event.type)) continue
    const list = index.get(event.origin_run_id) ?? []
    list.push(event)
    index.set(event.origin_run_id, list)
  }
  return index
}

/**
 * The `Turns as lanes` matrix (board 16).
 *
 * The matrix is the proposed conversation contract's own turns, so the recall
 * and tool lanes are that turn's real retrieval references and tool calls. Four
 * values the board fills have no field anywhere — the pack budget, the recall
 * query time, the per-turn token split and a per-turn extraction state — and each
 * one is named as missing rather than estimated.
 */
export function laneRows(conversation: ProposedConversation, memory: ProposedMemoryLookup): LaneRow[] {
  const writes = writesByRun(memory)
  const turns = conversation.turns
  return [
    {
      id: "recall",
      label: "Recall",
      tone: "memory" as const,
      cells: turns.map((turn) => {
        const injected = turn.retrievals.filter((retrieval) => retrieval.injected).length
        return {
          primary: `${formatGovernNumber(turn.retrievals.length)} recalled`,
          secondary: `${formatGovernNumber(injected)} injected`,
          tone: "memory" as const,
          missing: turn.retrievals.length === 0,
        }
      }),
    },
    {
      id: "pack",
      label: "Pack",
      tone: "factual" as const,
      cells: turns.map((turn) => ({
        primary: `${formatGovernNumber(packedTokens(turn))} tok`,
        secondary: "captured message tokens",
        tone: "factual" as const,
        missing: false,
      })),
    },
    {
      id: "model",
      label: "Model",
      tone: "llm" as const,
      cells: turns.map((turn) => ({
        primary: formatSessionLatency(turn.latency_ms),
        secondary: "token split not exposed",
        tone: "llm" as const,
        missing: false,
      })),
    },
    {
      id: "tools",
      label: "Tools",
      tone: "tool" as const,
      cells: turns.map((turn) => ({
        primary: `${formatGovernNumber(turn.tool_calls.length)} ${turn.tool_calls.length === 1 ? "call" : "calls"}`,
        secondary: turn.tool_calls.length > 0 ? [...new Set(turn.tool_calls.map((call) => call.name))].join(" · ") : null,
        tone: "tool" as const,
        missing: turn.tool_calls.length === 0,
      })),
    },
    {
      id: "extraction",
      label: "Extraction",
      tone: "info" as const,
      cells: turns.map((turn) => {
        const events = turn.run_id ? (writes.get(turn.run_id) ?? []) : []
        if (events.length === 0) return missingCell()
        return {
          primary: events[0]!.type,
          secondary: `${formatGovernNumber(events.length)} ${events.length === 1 ? "write" : "writes"}`,
          tone: "info" as const,
          missing: false,
        }
      }),
    },
    {
      id: "evidence",
      label: "Evidence",
      tone: "ok" as const,
      cells: turns.map((turn) =>
        turn.run_id
          ? { primary: turn.status, secondary: shortId(turn.run_id), tone: "ok" as const, missing: false }
          : missingCell(),
      ),
    },
  ]
}

/** The fields the lanes cannot fill, for the not-exposed strip under the matrix. */
export const LANE_MISSING_FIELDS = [
  { label: "Pack budget", source: "v2-contracts/conversation" },
  { label: "Recall query time", source: "v2-contracts/conversation" },
  { label: "Per-turn token split", source: "v2-contracts/conversation" },
  { label: "Per-turn extraction state", source: "operator.sessions.read.v1" },
]

/* ------------------------------------------------------------------ */
/* Memories                                                            */
/* ------------------------------------------------------------------ */

export type MemoryRole = "recalled" | "inserted" | "updated" | "merged"

export const MEMORY_ROLE_LABELS: Record<MemoryRole, string> = {
  recalled: "recalled",
  inserted: "inserted",
  updated: "updated",
  merged: "merged",
}

export type MemoryTouchedRow = {
  key: string
  memoryId: string
  /** Proposed memory text, or null when the proposed contract has no text for this id. */
  text: string | null
  kind: MemoryKind | null
  state: MemoryState | null
  confidence: number | null
  roles: MemoryRole[]
  /** 1-based turn numbers this memory was read or written in. */
  turns: number[]
  /** Written by a run the transcript has no turn for (for example, after the session ended). */
  afterSession: boolean
  score: number | null
  tokens: number | null
}

export type MemoryMatrixCell = { count: number; turns: number[] }

export type MemoryActivity = {
  rows: MemoryTouchedRow[]
  counts: Record<MemoryRole, number>
  distinct: number
  written: number
  read: number
  /** Turn numbers the matrix prints as columns, 1-based. */
  turns: number[]
  /** A trailing column for writes that no transcript turn owns. */
  afterSession: boolean
  matrix: { role: MemoryRole; cells: MemoryMatrixCell[]; after: number }[]
}

function emptyCounts(): Record<MemoryRole, number> {
  return { recalled: 0, inserted: 0, updated: 0, merged: 0 }
}

function roleForEvent(type: MemoryEventType): MemoryRole | null {
  if (type === "inserted") return "inserted"
  if (type === "updated") return "updated"
  if (type === "merged") return "merged"
  return null
}

function runTurnMap(conversation: ProposedConversation): Map<string, number> {
  const index = new Map<string, number>()
  for (const turn of conversation.turns) {
    if (turn.run_id) index.set(turn.run_id, turn.index + 1)
  }
  return index
}

type MemoryAccumulator = {
  id: string
  roles: Set<MemoryRole>
  turns: Set<number>
  afterSession: boolean
  score: number | null
  tokens: number | null
}

function accumulatorFor(map: Map<string, MemoryAccumulator>, memoryId: string): MemoryAccumulator {
  const found = map.get(memoryId)
  if (found) return found
  const created: MemoryAccumulator = { id: memoryId, roles: new Set(), turns: new Set(), afterSession: false, score: null, tokens: null }
  map.set(memoryId, created)
  return created
}

/**
 * `Memories touched in this session` (board 17).
 *
 * A memory appears when this session recalled it or a run of this session wrote
 * it. The text, kind, state and confidence come from the proposed memory
 * contract and are labelled as proposed wherever they render; a memory id the
 * proposed contract has no content for keeps its id and no text.
 *
 * The activity matrix counts **activity per turn**, not the row's aggregate: a
 * memory recalled in turn 1 and inserted in turn 2 must not appear under
 * "inserted" in turn 1, so each cell is filled from the event that landed there.
 */
export function memoryActivity(
  conversation: ProposedConversation,
  memory: ProposedMemoryLookup,
  retrievals: ProposedRetrieval[],
  sessionId: string,
): MemoryActivity {
  const turns = conversation.turns
  const turnNumbers = turns.map((turn) => turn.index + 1)
  const byRun = runTurnMap(conversation)
  const accumulators = new Map<string, MemoryAccumulator>()
  // `${role}:${turn}` (or `:after`) → the memory ids active in that cell.
  const cells = new Map<string, Set<string>>()
  const cellKey = (role: MemoryRole, turn: number | null): string => `${role}:${turn ?? "after"}`
  const addToCell = (role: MemoryRole, turn: number | null, memoryId: string): void => {
    const key = cellKey(role, turn)
    const set = cells.get(key) ?? new Set<string>()
    set.add(memoryId)
    cells.set(key, set)
  }

  for (const retrieval of retrievals) {
    if (retrieval.session_id !== sessionId) continue
    const entry = accumulatorFor(accumulators, retrieval.memory_id)
    const turn = retrieval.turn_index + 1
    entry.roles.add("recalled")
    entry.turns.add(turn)
    entry.score = entry.score === null ? retrieval.score : Math.max(entry.score, retrieval.score)
    entry.tokens = retrieval.tokens
    addToCell("recalled", turn, retrieval.memory_id)
  }

  for (const event of memory.events) {
    if (event.origin_session_id !== sessionId) continue
    const role = roleForEvent(event.type)
    if (!role) continue
    const entry = accumulatorFor(accumulators, event.memory_id)
    entry.roles.add(role)
    const turn = event.origin_run_id ? byRun.get(event.origin_run_id) : undefined
    if (turn === undefined) entry.afterSession = true
    else entry.turns.add(turn)
    addToCell(role, turn ?? null, event.memory_id)
  }

  const rows: MemoryTouchedRow[] = [...accumulators.values()]
    .map((entry) => {
      const content = memory.content && memory.content.memory_id === entry.id ? memory.content : null
      return {
        key: entry.id,
        memoryId: entry.id,
        text: content && content.content_captured ? content.content : null,
        kind: content?.kind ?? null,
        state: content?.state ?? null,
        confidence: content?.confidence ?? null,
        roles: [...entry.roles].sort((left, right) => MEMORY_ROLE_ORDER.indexOf(left) - MEMORY_ROLE_ORDER.indexOf(right)),
        turns: [...entry.turns].sort((left, right) => left - right),
        afterSession: entry.afterSession,
        score: entry.score,
        tokens: entry.tokens,
      }
    })
    .sort((left, right) => roleWeight(right.roles) - roleWeight(left.roles) || left.memoryId.localeCompare(right.memoryId))

  const counts = emptyCounts()
  for (const row of rows) for (const role of row.roles) counts[role] += 1

  const matrix = MEMORY_ROLE_ORDER.map((role) => {
    const activity = turnNumbers.map((number) => ({
      count: cells.get(cellKey(role, number))?.size ?? 0,
      turns: [number],
    }))
    return { role, cells: activity, after: cells.get(cellKey(role, null))?.size ?? 0 }
  })
  const afterSession = matrix.some((row) => row.after > 0)

  return {
    rows,
    counts,
    distinct: rows.length,
    written: rows.filter((row) => row.roles.some((role) => role !== "recalled")).length,
    read: rows.filter((row) => row.roles.includes("recalled")).length,
    turns: turnNumbers,
    afterSession,
    matrix,
  }
}

export const MEMORY_ROLE_ORDER: MemoryRole[] = ["recalled", "inserted", "updated", "merged"]

function roleWeight(roles: MemoryRole[]): number {
  return roles.includes("inserted") || roles.includes("updated") || roles.includes("merged") ? 1 : 0
}

/* ------------------------------------------------------------------ */
/* Evidence                                                            */
/* ------------------------------------------------------------------ */

export type CaptureTone = "ok" | "warn" | "crit" | "neutral"

export type CaptureSummary = {
  captured: number
  total: number
  complete: boolean
  tone: CaptureTone
  label: string
  helper: string
}

function traceComplete(turn: OperatorSessionTurn): boolean {
  return turn.trace?.completeness === "complete" && turn.trace.status === "ok"
}

/**
 * How much of the turn ledger was captured.
 *
 * `is_complete` is the contract's own per-turn flag; a turn whose trace is
 * `partial`, `sampled` or errored is not counted as captured even when the
 * checkpoint exists. The ratio is over the turns this read returned, so a
 * truncated read says so instead of implying a population.
 */
export function sessionCapture(session: OperatorSessionRecordDetail): CaptureSummary {
  const total = session.turns.length
  const captured = session.turns.filter((turn) => turn.is_complete && traceComplete(turn)).length
  if (total === 0) {
    return { captured: 0, total: 0, complete: false, tone: "neutral", label: "none", helper: "no turns recorded" }
  }
  const complete = captured === total && !session.turns_truncated
  return {
    captured,
    total,
    complete,
    tone: complete ? "ok" : captured > 0 ? "warn" : "crit",
    label: complete ? "complete" : captured > 0 ? "partial" : "missing",
    helper: `${formatGovernNumber(captured)} of ${formatGovernNumber(total)} turns`,
  }
}

export type CaptureRow = {
  key: string
  turnIndex: number
  capturedAt: string
  captured: string
  completeness: string
  tone: CaptureTone
  traceId: string | null
  runId: string | null
  evidenceHref: string | null
}

/**
 * A turn's evidence link, carrying the list the session was opened from.
 *
 * Explore's back action returns to this session (with its own return target), and
 * the session's back action still returns to that list — the same two-hop shape
 * the detail view used before the tabs became routes.
 */
export function turnTraceHref(sessionId: string, returnTo: string, traceId: string): string {
  const session = `/sessions/${encodeURIComponent(sessionId)}`
  const back = returnTo && returnTo !== session ? `${session}?return=${encodeURIComponent(returnTo)}` : session
  return `/explore/t/${encodeURIComponent(traceId)}?return=${encodeURIComponent(back)}`
}

export function captureRows(session: OperatorSessionRecordDetail, returnTo: string): CaptureRow[] {
  return session.turns.map((turn) => {
    const trace = turn.trace
    return {
      key: turn.id,
      turnIndex: turn.turn_index,
      capturedAt: turn.created_at,
      captured: trace ? "run + span record" : "checkpoint only",
      completeness: trace?.completeness ?? "not recorded",
      tone: !trace ? "neutral" : trace.completeness === "complete" && trace.status === "ok" ? "ok" : "warn",
      traceId: trace?.trace_id ?? null,
      runId: trace?.run_id ?? null,
      evidenceHref: trace ? turnTraceHref(session.id, returnTo, trace.trace_id) : null,
    }
  })
}

/** The five nodes of the delivery path (board 18). */
export const DELIVERY_NODES = [
  { id: "capture", label: "Capture" },
  { id: "outbox", label: "Outbox" },
  { id: "relay", label: "Relay" },
  { id: "clickhouse", label: "ClickHouse" },
  { id: "qdrant", label: "Qdrant" },
] as const

/**
 * The Evidence verdict (board 18).
 *
 * It is a statement about the record, not a delivery guarantee: the session read
 * carries capture completeness and the fence version, and nothing about delivery
 * to the projection sinks. `sessionCapture` supplies the numbers; the copy says
 * exactly what they cover.
 */
export type EvidenceVerdict = {
  tone: "healthy" | "attention" | "unknown"
  title: string
  body: string
  meta: string
}

export function evidenceVerdict(session: OperatorSessionRecordDetail): EvidenceVerdict {
  const capture = sessionCapture(session)
  const fence = `fence ${formatGovernNumber(session.evidence_fence_version)}`
  if (capture.total === 0) {
    return {
      tone: "unknown",
      title: "No turn was captured for this session",
      body: "The session record exists but holds no turn checkpoint, so there is nothing to re-prove yet.",
      meta: `operator.sessions.read.v1 · ${fence}`,
    }
  }
  if (capture.complete) {
    return {
      tone: "healthy",
      title: "Evidence is complete for this session",
      body: `All ${formatGovernNumber(capture.total)} turns hold a complete checkpoint and a complete run record, ${fence}. Delivery to the projection sinks is not part of this contract and is not claimed.`,
      meta: `operator.sessions.read.v1 · ${fence}`,
    }
  }
  const missing = capture.total - capture.captured
  if (capture.captured === 0) {
    return {
      tone: "attention",
      title: "No turn holds a complete capture yet",
      body: `None of the ${formatGovernNumber(capture.total)} recorded turns holds both a complete checkpoint and a complete run record, ${fence}. The table below shows what each turn did record.`,
      meta: `operator.sessions.read.v1 · ${fence}`,
    }
  }
  return {
    tone: "attention",
    title: "Evidence is partial for this session",
    body: `${formatGovernNumber(missing)} of ${formatGovernNumber(capture.total)} turns lack a complete checkpoint or a complete run record, ${fence}. The tab shows what was captured and marks the rest.`,
    meta: `operator.sessions.read.v1 · ${fence}`,
  }
}

/* ------------------------------------------------------------------ */
/* Raw                                                                 */
/* ------------------------------------------------------------------ */

export type RawSegmentId = "envelope" | "turns" | "content"

export const RAW_SEGMENTS: { id: RawSegmentId; label: string; disabled: boolean }[] = [
  { id: "envelope", label: "Envelope", disabled: false },
  { id: "turns", label: "Turns", disabled: false },
  // Message content has no route and is gated by the capture policy, so the
  // segment stays disabled rather than showing an empty JSON block.
  { id: "content", label: "Content", disabled: true },
]

/**
 * The served envelope, with the turn array elided.
 *
 * Every key and value is the field the BFF returned; only the `turns` array is
 * replaced by a marker, because the Turns segment renders it in full. Nothing is
 * added: no cost, no revision, no field the contract does not carry.
 */
export function rawEnvelopeText(session: OperatorSessionRecordDetail): string {
  const { turns, ...rest } = session
  const body = JSON.stringify(rest, null, 2)
  const marker = `  "turns": [ …${formatGovernNumber(turns.length)} ${turns.length === 1 ? "item" : "items"}; select Turns ]`
  return `${body.slice(0, -1).trimEnd()},\n${marker}\n}`
}

export function rawTurnsText(session: OperatorSessionRecordDetail): string {
  return JSON.stringify(session.turns, null, 2)
}

export const SOURCE_CONTRACTS = [
  { label: "Envelope", value: "operator.sessions.read.v1" },
  { label: "Turns", value: "operator.sessions.read.v1 · turns[]" },
  { label: "Content", value: "not served · capture policy gated" },
  { label: "Route", value: "/api/operator/sessions/:id" },
]

/* ------------------------------------------------------------------ */
/* Live reads                                                          */
/* ------------------------------------------------------------------ */

/** The API's page cap. The agent-name join cannot see agents outside this page. */
export const SESSION_AGENT_QUERY = new URLSearchParams({ limit: "100" })

/* ------------------------------------------------------------------ */
/* The read                                                            */
/* ------------------------------------------------------------------ */

export type SessionDetailRead = {
  sessionId: string
  session: OperatorSessionRecordDetail | null
  /** The agent's name from the agents page join, or null when the join misses. */
  agentName: string | null
  loading: boolean
  /** The raw read failure, for copy that keys off the API's error code. */
  error: unknown
  /** Null while the read is pending or after it resolved. */
  failure: SessionReadFailure | null
  notFound: boolean
  /** 401 or 403, kept separate from an unavailable dependency. */
  authStatus: 401 | 403 | null
  tab: SessionTabId
  /** The list this record was opened from, sanitised to a list path. */
  returnTo: string
  retry: () => Promise<void>
}

/**
 * The one session detail read, shared by the shell and its tabs.
 *
 * `useOperatorSession` keys its `useAsyncData` by the request URL, so the shell
 * and a tab that calls this composable share one read: the server issues one
 * request and the payload is written once. The failure is derived from the
 * serialised error rather than recorded in page state, so the server and the
 * hydrated browser classify it identically.
 */
export function useSessionDetail(): SessionDetailRead {
  const route = useRoute()
  const sessionId = computed(() => String(route.params.sessionId ?? ""))
  const state = useOperatorSession(() => sessionId.value)
  // The API has no agents-by-id read, so the name is joined from one agents page
  // and falls back to the id the session itself carries.
  const agents = useOperatorAgents(() => SESSION_AGENT_QUERY)
  const session = computed(() => state.data.value ?? null)
  const agentName = computed(() => {
    const agentId = session.value?.agent_id
    if (!agentId) return null
    return (agents.data.value?.data ?? []).find((agent) => agent.id === agentId)?.name ?? null
  })
  const failure = computed<SessionReadFailure | null>(() =>
    state.error.value ? describeSessionReadFailure(state.error.value) : null,
  )
  const authStatus = computed<401 | 403 | null>(() =>
    failure.value?.status === 401 || failure.value?.status === 403 ? failure.value.status : null,
  )
  return {
    get sessionId(): string {
      return sessionId.value
    },
    get session(): OperatorSessionRecordDetail | null {
      return session.value
    },
    get agentName(): string | null {
      return agentName.value
    },
    get loading(): boolean {
      return !session.value && !failure.value && (state.status.value === "pending" || state.status.value === "idle")
    },
    get error(): unknown {
      return state.error.value
    },
    get failure(): SessionReadFailure | null {
      return failure.value
    },
    get notFound(): boolean {
      return failure.value?.status === 404
    },
    get authStatus(): 401 | 403 | null {
      return authStatus.value
    },
    get tab(): SessionTabId {
      return sessionTabFromPath(route.path)
    },
    get returnTo(): string {
      return safeSessionReturn(route.query.return)
    },
    retry: async () => {
      await state.refresh()
    },
  }
}
