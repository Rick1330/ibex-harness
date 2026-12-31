import { describe, expect, it } from "vitest"

import {
  DELIVERY_NODES,
  sessionDetailTitle,
  MEMORY_ROLE_ORDER,
  SESSION_TABS,
  captureRows,
  evidenceVerdict,
  laneRows,
  memoryActivity,
  memoryMismatch,
  proposedMismatch,
  rawEnvelopeText,
  rawTurnsText,
  relatedDirectiveHref,
  sessionCapture,
  sessionHeaderChips,
  sessionTabFromPath,
  sessionTabHrefs,
  sessionTurnsLabel,
  transcriptTotals,
  transcriptTurns,
  turnColumns,
  turnMatches,
  turnStepLabel,
  turnTraceHref,
} from "../app/lib/session-detail"
import { fixtures } from "../app/lib/v2-fixtures"
import {
  OperatorSessionRecordDetailSchema,
  type OperatorSessionRecordDetail,
  type OperatorSessionTurn,
} from "../shared/operator/contracts"

const SESSION = "88888888-8888-4888-8888-888888888888"
const AGENT = "33333333-3333-4333-8333-333333333333"
const RUN = "11111111-1111-4111-8111-111111111111"

function turn(overrides: Partial<OperatorSessionTurn> = {}): OperatorSessionTurn {
  return {
    id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    turn_index: 0,
    request_id: "req-1",
    input_tokens: 10,
    output_tokens: 20,
    model: "gpt-4.1",
    provider: "openai",
    latency_ms: 1_100,
    is_streaming: false,
    is_complete: true,
    created_at: "2026-11-24T11:46:02.000Z",
    trace: {
      trace_id: "trace-live-1",
      run_id: RUN,
      completeness: "complete",
      status: "ok",
      error_code: null,
      started_at: "2026-11-24T11:46:02.000Z",
      ended_at: "2026-11-24T11:46:03.000Z",
    },
    ...overrides,
  }
}

function session(overrides: Partial<OperatorSessionRecordDetail> = {}): OperatorSessionRecordDetail {
  return OperatorSessionRecordDetailSchema.parse({
    id: SESSION,
    agent_id: AGENT,
    external_id: "conv_7K2M9XQ4",
    status: "completed",
    model: "gpt-4.1",
    provider: "openai",
    directive_version_id: null,
    turn_count: 1,
    total_input_tokens: 9_412,
    total_output_tokens: 2_204,
    total_latency_ms: 1_100,
    last_extracted_turn: 0,
    lifecycle_revision: 3,
    evidence_fence_version: 6,
    created_at: "2026-11-24T11:41:00.000Z",
    updated_at: "2026-11-24T11:44:03.000Z",
    completed_at: "2026-11-24T11:46:30.000Z",
    turns: [turn()],
    turns_truncated: false,
    ...overrides,
  })
}

describe("session tabs", () => {
  it("maps each route to its tab", () => {
    expect(sessionTabFromPath(`/sessions/${SESSION}`)).toBe("conversation")
    expect(sessionTabFromPath(`/sessions/${SESSION}/`)).toBe("conversation")
    expect(sessionTabFromPath(`/sessions/${SESSION}/timeline`)).toBe("timeline")
    expect(sessionTabFromPath(`/sessions/${SESSION}/memories`)).toBe("memories")
    expect(sessionTabFromPath(`/sessions/${SESSION}/evidence`)).toBe("evidence")
    expect(sessionTabFromPath(`/sessions/${SESSION}/raw`)).toBe("raw")
    expect(sessionTabFromPath(`/sessions/${SESSION}/unknown`)).toBe("conversation")
    expect(SESSION_TABS).toHaveLength(5)
  })

  it("carries the list a session was opened from into every tab", () => {
    const hrefs = sessionTabHrefs(SESSION, "/sessions?status=completed")
    const suffix = `?return=${encodeURIComponent("/sessions?status=completed")}`
    expect(hrefs.conversation).toBe(`/sessions/${SESSION}${suffix}`)
    expect(hrefs.timeline).toBe(`/sessions/${SESSION}/timeline${suffix}`)
    expect(hrefs.memories).toBe(`/sessions/${SESSION}/memories${suffix}`)
    expect(hrefs.evidence).toBe(`/sessions/${SESSION}/evidence${suffix}`)
    expect(hrefs.raw).toBe(`/sessions/${SESSION}/raw${suffix}`)
  })

  it("does not encode the record itself, or the default list, as a return target", () => {
    expect(sessionTabHrefs(SESSION, `/sessions/${SESSION}`).timeline).toBe(`/sessions/${SESSION}/timeline`)
    expect(sessionTabHrefs(SESSION, "/sessions").raw).toBe(`/sessions/${SESSION}/raw`)
    expect(sessionTabHrefs(SESSION, null).evidence).toBe(`/sessions/${SESSION}/evidence`)
  })
})

describe("session header", () => {
  it("reads every chip from a contract field", () => {
    const chips = sessionHeaderChips(session())
    const keys = chips.map((chip) => chip.key)
    expect(keys).toEqual(["external", "session", "model", "turns", "tokens", "latency"])
    expect(chips.find((chip) => chip.key === "tokens")?.value).toBe("11.6k tokens")
    expect(chips.find((chip) => chip.key === "turns")?.value).toBe("1 turn")
    expect(chips.find((chip) => chip.key === "latency")?.value).toBe("1.1 s")
  })

  it("omits the external id chip when the field is null", () => {
    const chips = sessionHeaderChips(session({ external_id: null }))
    expect(chips.map((chip) => chip.key)).not.toContain("external")
  })

  it("pluralises the turn chip", () => {
    expect(sessionTurnsLabel(0)).toBe("0 turns")
    expect(sessionTurnsLabel(4)).toBe("4 turns")
  })
})

describe("transcript", () => {
  const memory = { content: fixtures.memoryContent, events: fixtures.memoryEvents }
  const turns = transcriptTurns(fixtures.conversation, memory)

  it("numbers turns from one and keeps the contract's own start and latency", () => {
    expect(turns.map((entry) => entry.number)).toEqual([1, 2])
    expect(turns[0]?.latencyMs).toBe(1_850)
    expect(turns[0]?.latencyLabel).toBe("1.9 s")
  })

  it("withholds a redacted message and states the field count", () => {
    const second = turns[1]!
    const user = second.promptMessages.find((message) => message.role === "user")!
    expect(user.content).toBeNull()
    expect(user.withheld).toBe("2 redacted fields withheld")
  })

  it("renders a clean message in full", () => {
    const first = turns[0]!
    const user = first.promptMessages.find((message) => message.role === "user")!
    expect(user.content).toBe("Where is my order #48213? It was due Friday.")
    expect(user.withheld).toBeNull()
  })

  it("joins memory writes on the run id the contract carries", () => {
    // turn 2 is run_77b032, which the proposed memory events name as the origin
    // of the extracted and inserted events; the update belongs to run_77b034.
    expect(turns[1]?.writes.map((write) => write.type)).toEqual(["inserted"])
    expect(turns[1]?.writes[0]?.text).toBe(fixtures.memoryContent.content)
  })

  it("labels a recall with the proposed memory text and keeps the score", () => {
    expect(turns[0]?.recalls[0]?.text).toBe(fixtures.memoryContent.content)
    expect(turns[0]?.recalls[0]?.score).toBe(0.91)
  })

  it("counts only what the contract lists", () => {
    const totals = transcriptTotals(turns)
    expect(totals.turns).toBe(2)
    expect(totals.recalls).toBe(3)
    expect(totals.injected).toBe(2)
    expect(totals.tools).toBe(2)
    expect(totals.writes).toBe(1)
    expect(totals.withEvidence).toBe(2)
    expect(totals.errors).toBe(0)
  })

  it("matches on rendered text only", () => {
    expect(turnMatches(turns[0]!, "48213")).toBe(true)
    expect(turnMatches(turns[0]!, "lookup_order")).toBe(true)
    // The redacted address is not in the rendered text, so it cannot match.
    expect(turnMatches(turns[1]!, "Bridge Street")).toBe(false)
    expect(turnMatches(turns[1]!, "")).toBe(true)
  })

  it("labels a turn step from its first tool and falls back to Message", () => {
    expect(turnStepLabel(turns[0]!)).toBe("lookup_order")
    expect(turnStepLabel(turns[1]!)).toBe("reroute_parcel")
    expect(turnStepLabel({ ...turns[0]!, tools: [] })).toBe("Message")
    expect(
      turnStepLabel({
        ...turns[0]!,
        tools: [{ ...turns[0]!.tools[0]!, name: "lookup_order · 48213" }],
      }),
    ).toBe("lookup_order")
  })
})

describe("timeline lanes", () => {
  const memory = { content: fixtures.memoryContent, events: fixtures.memoryEvents }
  const lanes = laneRows(fixtures.conversation, memory)

  it("draws one column per proposed turn, proportional to latency", () => {
    const columns = turnColumns(fixtures.conversation)
    expect(columns.map((column) => column.number)).toEqual([1, 2])
    expect(columns[0]?.percent).toBe(100)
    expect(columns[1]?.percent).toBe(61)
  })

  it("keeps the board's lane order", () => {
    expect(lanes.map((lane) => lane.id)).toEqual(["recall", "pack", "model", "tools", "extraction", "evidence"])
  })

  it("reports a lane with no field as missing", () => {
    const extraction = lanes.find((lane) => lane.id === "extraction")!
    expect(extraction.cells[0]?.missing).toBe(true)
    expect(extraction.cells[1]?.primary).toBe("inserted")
  })

  it("sums captured message tokens rather than inventing a pack budget", () => {
    const pack = lanes.find((lane) => lane.id === "pack")!
    expect(pack.cells[0]?.primary).toBe("81 tok")
    expect(pack.cells[0]?.secondary).toBe("captured message tokens")
  })
})

describe("memory activity", () => {
  const memory = { content: fixtures.memoryContent, events: fixtures.memoryEvents }
  const activity = memoryActivity(
    fixtures.conversation,
    memory,
    fixtures.retrievals,
    fixtures.conversation.session_id,
  )

  it("lists only this session's memories", () => {
    expect(activity.rows).toHaveLength(1)
    expect(activity.rows[0]?.memoryId).toBe(fixtures.memoryContent.memory_id)
    expect(activity.distinct).toBe(1)
  })

  it("keeps every role the session gave a memory", () => {
    const row = activity.rows[0]!
    expect(row.roles).toEqual(["recalled", "inserted", "updated"])
    expect(row.turns).toEqual([1, 2])
    expect(row.score).toBe(0.91)
    expect(row.tokens).toBe(24)
  })

  it("counts activity per turn, not from the row's aggregate", () => {
    const recalled = activity.matrix.find((row) => row.role === "recalled")!
    const inserted = activity.matrix.find((row) => row.role === "inserted")!
    // The memory was recalled in both turns, so recalled has a cell in each.
    expect(recalled.cells.map((cell) => cell.count)).toEqual([1, 1])
    // It was inserted by run_77b032, which is turn 2 only: turn 1 stays empty.
    expect(inserted.cells.map((cell) => cell.count)).toEqual([0, 1])
    expect(inserted.after).toBe(0)
  })

  it("places a write the transcript has no turn for after the session", () => {
    const updated = activity.matrix.find((row) => row.role === "updated")!
    expect(updated.after).toBe(1)
    expect(activity.afterSession).toBe(true)
  })

  it("counts each role once per memory, not once per event", () => {
    expect(activity.counts).toEqual({ recalled: 1, inserted: 1, updated: 1, merged: 0 })
    expect(activity.written).toBe(1)
    expect(activity.read).toBe(1)
  })

  it("keeps the board's role order", () => {
    expect(MEMORY_ROLE_ORDER).toEqual(["recalled", "inserted", "updated", "merged"])
    expect(activity.matrix.map((row) => row.role)).toEqual(MEMORY_ROLE_ORDER)
  })

  it("names no memory when the session id does not match", () => {
    const other = memoryActivity(fixtures.conversation, memory, fixtures.retrievals, SESSION)
    expect(other.rows).toHaveLength(0)
  })
})

describe("evidence", () => {
  it("calls a session complete only when every turn is captured", () => {
    const capture = sessionCapture(session())
    expect(capture.complete).toBe(true)
    expect(capture.captured).toBe(1)
    expect(capture.helper).toBe("1 of 1 turns")
  })

  it("reports a turn with no trace as uncaptured", () => {
    const bare = session({ turns: [turn({ trace: null })], turn_count: 1 })
    expect(sessionCapture(bare).label).toBe("missing")
    expect(sessionCapture(bare).captured).toBe(0)
    expect(evidenceVerdict(bare).title).toBe("No turn holds a complete capture yet")
  })

  it("is partial when some turns captured and some did not", () => {
    const mixed = session({
      turns: [turn(), turn({ id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", turn_index: 1, trace: null })],
      turn_count: 2,
    })
    const capture = sessionCapture(mixed)
    expect(capture.complete).toBe(false)
    expect(capture.label).toBe("partial")
    expect(evidenceVerdict(mixed).title).toBe("Evidence is partial for this session")
  })

  it("is partial when the read truncated the ledger", () => {
    const capture = sessionCapture(session({ turns_truncated: true }))
    expect(capture.complete).toBe(false)
  })

  it("reports no capture rather than a zero ratio", () => {
    const capture = sessionCapture(session({ turns: [], turn_count: 0 }))
    expect(capture.label).toBe("none")
    expect(capture.tone).toBe("neutral")
    expect(evidenceVerdict(session({ turns: [] })).tone).toBe("unknown")
  })

  it("never claims delivery", () => {
    const verdict = evidenceVerdict(session())
    expect(verdict.body).toContain("Delivery to the projection sinks is not part of this contract")
  })

  it("links a turn to its trace and back to the session", () => {
    const rows = captureRows(session(), "/sessions?status=completed")
    expect(rows[0]?.traceId).toBe("trace-live-1")
    expect(rows[0]?.evidenceHref).toBe(
      `/explore/t/trace-live-1?return=${encodeURIComponent(
        `/sessions/${SESSION}?return=${encodeURIComponent("/sessions?status=completed")}`,
      )}`,
    )
    expect(rows[0]?.tone).toBe("ok")
  })

  it("keeps the documented delivery path", () => {
    expect(DELIVERY_NODES.map((node) => node.id)).toEqual([
      "capture",
      "outbox",
      "relay",
      "clickhouse",
      "qdrant",
    ])
  })

  it("builds the trace link without a return when there is none", () => {
    expect(turnTraceHref(SESSION, `/sessions/${SESSION}`, "trace-1")).toBe(
      `/explore/t/trace-1?return=${encodeURIComponent(`/sessions/${SESSION}`)}`,
    )
  })
})

describe("raw envelope", () => {
  it("keeps every served key and elides only the turns array", () => {
    const record = session()
    const text = rawEnvelopeText(record)
    const parsed = JSON.parse(text.replace(/,?\n {2}"turns": \[ …1 item; select Turns \]\n\}$/, "\n}")) as Record<
      string,
      unknown
    >
    expect(Object.keys(parsed).sort()).toEqual(
      Object.keys(record)
        .filter((key) => key !== "turns")
        .sort(),
    )
    expect(Object.keys(parsed)).not.toContain("cost")
    expect(text).toContain(`"turns": [ …1 item; select Turns ]`)
  })

  it("serialises the turns array in full", () => {
    const record = session()
    expect(JSON.parse(rawTurnsText(record))).toEqual(record.turns)
  })
})

describe("detail title", () => {
  const proposed = { tab: "conversation" as const, sessionId: SESSION, proposedTitle: "Where is my order?" }

  it("uses the proposed title only when the proposed contract covers the session", () => {
    expect(sessionDetailTitle({ ...proposed, conversationSessionId: SESSION })).toBe("Where is my order?")
  })

  it("keeps the record identity when the fixture describes another session", () => {
    expect(sessionDetailTitle({ ...proposed, conversationSessionId: fixtures.conversation.session_id })).toBe(
      "Session 88888888…8888",
    )
  })

  it("shows the served id on Raw whatever the proposed contract says", () => {
    expect(
      sessionDetailTitle({ ...proposed, tab: "raw", conversationSessionId: SESSION }),
    ).toBe(SESSION)
  })
})

describe("proposed contract labelling", () => {
  it("states a session mismatch in both layers", () => {
    expect(proposedMismatch(fixtures.conversation, fixtures.conversation.session_id)).toBeNull()
    expect(proposedMismatch(fixtures.conversation, SESSION)).toContain("labelled fixture")
    expect(memoryMismatch(fixtures.conversation.session_id, SESSION)).toContain("labelled fixture")
  })
})

describe("the directive link", () => {
  const VERSION = "5b1f0c3a-9d2e-4a77-8b10-6c3d9e8f7a21"

  it("links a pinned session to its agent's Directive tab, not to the version id", () => {
    // `/directives/:directiveId` looks up `directives.id`; the session carries a
    // directive **version** id, and no contract maps the two. The version id
    // therefore resolved to a not-found page.
    const href = relatedDirectiveHref({ agent_id: AGENT, directive_version_id: VERSION })
    expect(href).toBe(`/agents/${AGENT}/directive`)
    expect(href).not.toContain(VERSION)
  })

  it("keeps the index for a session with no directive pinned", () => {
    expect(relatedDirectiveHref({ agent_id: AGENT, directive_version_id: null })).toBe("/directives")
  })

  it("scopes the link to the session's own agent", () => {
    const other = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    expect(relatedDirectiveHref({ agent_id: other, directive_version_id: VERSION })).toBe(
      `/agents/${other}/directive`,
    )
  })
})
