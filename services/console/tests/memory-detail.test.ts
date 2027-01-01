import { describe, expect, it } from "vitest"

import {
  DEFAULT_RETRIEVAL_FILTERS,
  MEMORY_TABS,
  buildRetrievalFacets,
  filterRetrievalRows,
  lineageTargetLinkable,
  memoryContentMismatch,
  memoryCounters,
  memoryEventRows,
  memoryEvidenceVerdict,
  memoryHeaderChips,
  memoryIdentity,
  memoryLifecycleSteps,
  memoryLineageNodes,
  memoryLineageOrigin,
  memoryLineageRelations,
  memoryLineageSummary,
  memoryLineageUse,
  memoryTabFromPath,
  memoryTabHrefs,
  memoryDetailTitle,
  proposedLineage,
  retrievalScoreBucket,
} from "../app/lib/memory-detail"
import {
  memoryRetrievalRows,
  memoryRowContent,
  retrievalSeries,
} from "../app/lib/memory-content"
import { fixtures } from "../app/lib/v2-fixtures"
import {
  OperatorMemoryDetailSchema,
  type OperatorMemoryDetail,
  type OperatorMemoryLineage,
} from "../shared/operator/contracts"

const MEMORY = "44444444-4444-4444-8444-444444444444"
const AGENT = "33333333-3333-4333-8333-333333333333"
const SESSION = "88888888-8888-4888-8888-888888888888"

function lineage(overrides: Partial<OperatorMemoryLineage> = {}): OperatorMemoryLineage {
  return {
    superseded_by: null,
    merged_into: null,
    tip: { id: MEMORY, status: "active", tombstoned: false },
    replaces: [],
    replaced_by: [],
    edges_truncated: false,
    ...overrides,
  }
}

function memory(overrides: Record<string, unknown> = {}): OperatorMemoryDetail {
  return OperatorMemoryDetailSchema.parse({
    id: MEMORY,
    agent_id: AGENT,
    session_id: SESSION,
    category: "factual",
    status: "active",
    source: "extracted",
    confidence: 0.8,
    usefulness_score: 0.5,
    content_tokens: 12,
    retrieval_count: 3,
    last_retrieved_at: "2026-11-24T11:50:44.000Z",
    pii_detected: false,
    pii_redacted: false,
    visibility: "agent",
    pinned: false,
    tags: ["refund", "payments"],
    lifecycle_revision: 1,
    tombstoned: false,
    expires_at: null,
    valid_from: "2026-11-24T11:42:12.000Z",
    valid_until: null,
    observed_at: "2026-11-24T11:42:12.000Z",
    created_at: "2026-11-24T11:42:12.000Z",
    updated_at: "2026-11-24T11:44:03.000Z",
    lineage: lineage(),
    lifecycle: { events: [], truncated: false },
    ...overrides,
  })
}

describe("memory tabs", () => {
  it("maps each route to its tab", () => {
    expect(memoryTabFromPath(`/memories/${MEMORY}`)).toBe("overview")
    expect(memoryTabFromPath(`/memories/${MEMORY}/`)).toBe("overview")
    expect(memoryTabFromPath(`/memories/${MEMORY}/history`)).toBe("history")
    expect(memoryTabFromPath(`/memories/${MEMORY}/retrievals`)).toBe("retrievals")
    expect(memoryTabFromPath(`/memories/${MEMORY}/lineage`)).toBe("lineage")
    expect(memoryTabFromPath(`/memories/${MEMORY}/evidence`)).toBe("evidence")
    expect(memoryTabFromPath(`/memories/${MEMORY}/unknown`)).toBe("overview")
    expect(MEMORY_TABS).toHaveLength(5)
    expect(MEMORY_TABS.find((tab) => tab.id === "overview")?.label).toBe("Summary")
  })

  it("carries the list a memory was opened from into every tab", () => {
    const hrefs = memoryTabHrefs(MEMORY, "/memories?status=quarantined")
    const suffix = `?return=${encodeURIComponent("/memories?status=quarantined")}`
    expect(hrefs.overview).toBe(`/memories/${MEMORY}${suffix}`)
    expect(hrefs.history).toBe(`/memories/${MEMORY}/history${suffix}`)
    expect(hrefs.retrievals).toBe(`/memories/${MEMORY}/retrievals${suffix}`)
    expect(hrefs.lineage).toBe(`/memories/${MEMORY}/lineage${suffix}`)
    expect(hrefs.evidence).toBe(`/memories/${MEMORY}/evidence${suffix}`)
  })

  it("does not encode the record itself, or the default list, as a return target", () => {
    expect(memoryTabHrefs(MEMORY, `/memories/${MEMORY}`).history).toBe(`/memories/${MEMORY}/history`)
    expect(memoryTabHrefs(MEMORY, "/memories").retrievals).toBe(`/memories/${MEMORY}/retrievals`)
    expect(memoryTabHrefs(MEMORY, null).evidence).toBe(`/memories/${MEMORY}/evidence`)
  })
})

describe("memory header", () => {
  it("uses the proposed text only when the proposed contract covers the record", () => {
    expect(
      memoryDetailTitle({ memoryId: MEMORY, proposedMemoryId: MEMORY, proposedText: "Prefers office reroutes" }),
    ).toBe("“Prefers office reroutes”")
    expect(
      memoryDetailTitle({ memoryId: MEMORY, proposedMemoryId: fixtures.memoryContent.memory_id, proposedText: "Fixture" }),
    ).toBe("Memory 44444444…4444")
    expect(memoryDetailTitle({ memoryId: MEMORY, proposedMemoryId: MEMORY, proposedText: null })).toBe(
      "Memory 44444444…4444",
    )
  })

  it("reads every chip from a served field", () => {
    const chips = memoryHeaderChips(memory())
    const keys = chips.map((chip) => chip.key)
    expect(keys.slice(0, 3)).toEqual(["memory", "category", "confidence"])
    expect(keys).toContain("tag-refund")
    expect(chips.find((chip) => chip.key === "memory")?.value).toBe(MEMORY)
    expect(chips.find((chip) => chip.key === "category")?.value).toBe("factual")
    expect(chips.find((chip) => chip.key === "confidence")?.value).toBe("confidence 0.80")
  })

  it("has one full agent UUID in the identity list", () => {
    const identity = memoryIdentity(memory())
    expect(identity.find((item) => item.label === "Agent ID")?.value).toBe(AGENT)
  })

  it("counts content tokens once, from the live field", () => {
    const counters = memoryCounters(memory())
    expect(counters.filter((counter) => counter.label === "Content tokens")).toHaveLength(1)
    expect(counters.find((counter) => counter.label === "Content tokens")?.value).toBe("12")
    expect(counters.find((counter) => counter.label === "Retrievals")?.value).toBe("3")
  })
})

describe("memory content and history", () => {
  it("keeps the redaction note beside the captured text", () => {
    const row = memoryRowContent({
      content: fixtures.memoryContent,
      events: fixtures.memoryEvents,
      retrievals: fixtures.retrievals,
      lineage: fixtures.memoryLineage,
    })
    expect(row.memoryId).toBe(fixtures.memoryContent.memory_id)
    expect(row.text).toBe(fixtures.memoryContent.content)
    expect(row.redactionNote).toBe("1 redacted field")
  })

  it("sorts lifecycle events oldest first and labels the type", () => {
    const rows = memoryEventRows(fixtures.memoryEvents, fixtures.memoryContent.memory_id)
    expect(rows.map((row) => row.type)).toEqual(["extracted", "inserted", "updated"])
    expect(rows[0]?.typeLabel).toBe("Extracted")
    expect(rows[2]?.note).toBe("Narrowed to weekdays.")
  })

  it("states the proposed content mismatch for another memory", () => {
    expect(memoryContentMismatch(fixtures.memoryContent.memory_id, fixtures.memoryContent.memory_id)).toBeNull()
    expect(memoryContentMismatch(fixtures.memoryContent.memory_id, MEMORY)).toContain("labelled fixture")
  })
})

describe("memory retrievals", () => {
  const rows = memoryRetrievalRows(fixtures.retrievals, fixtures.memoryContent.memory_id)

  it("maps the proposed retrieval fields and sorts newest first", () => {
    expect(rows.map((row) => row.sessionShort)).toEqual(["1b72d0a9…4a5b", "7c3f9e21…6e7f", "7c3f9e21…6e7f"])
    expect(rows[0]?.turnLabel).toBe("T1")
    expect(rows[0]?.scoreLabel).toBe("0.64")
    expect(rows[0]?.packedLabel).toBe("no (budget)")
    expect(rows[1]?.rankLabel).toBe("#1")
  })

  it("leaves the title and agent absent rather than inventing them", () => {
    expect(rows[0]?.sessionTitle).toBeNull()
    expect(rows[0]?.agentName).toBeNull()
  })

  it("draws a trailing 30-day series ending at the newest retrieval", () => {
    const series = retrievalSeries(fixtures.retrievals, fixtures.memoryContent.memory_id, 30)
    expect(series.days).toBe(30)
    expect(series.bars).toHaveLength(30)
    expect(series.bars.reduce((sum, value) => sum + value, 0)).toBe(3)
    expect(series.sessions).toBe(2)
    expect(series.maximum).toBe(3)
  })

  it("filters by session, turn, score and packed", () => {
    expect(filterRetrievalRows(rows, { ...DEFAULT_RETRIEVAL_FILTERS, search: "1b72d0a9" })).toHaveLength(1)
    expect(filterRetrievalRows(rows, { ...DEFAULT_RETRIEVAL_FILTERS, packed: "no" })).toHaveLength(1)
    expect(filterRetrievalRows(rows, { ...DEFAULT_RETRIEVAL_FILTERS, turn: 2 })).toHaveLength(1)
    expect(filterRetrievalRows(rows, { ...DEFAULT_RETRIEVAL_FILTERS, score: "0.80-1.00" })).toHaveLength(2)
  })

  it("counts each facet against the other filters", () => {
    const facets = buildRetrievalFacets(rows, { ...DEFAULT_RETRIEVAL_FILTERS, packed: "yes" })
    expect(facets.packed.find((value) => value.value === "yes")?.count).toBe(2)
    expect(facets.packed.find((value) => value.value === "no")?.count).toBe(1)
    expect(facets.turn.map((value) => value.value)).toEqual(["1", "2"])
    expect(retrievalScoreBucket(0.5)).toBe("0.50-0.80")
  })
})

describe("memory lineage", () => {
  it("draws the five-node chain from served fields", () => {
    const nodes = memoryLineageNodes(memory(), null)
    expect(nodes.map((node) => node.id)).toEqual(["source", "extraction", "merge", "memory", "use"])
    expect(nodes[0]?.detail).toContain("88888888")
    expect(nodes[4]?.detail).toBe("3 recorded retrievals")
  })

  it("says when no source session is recorded", () => {
    const nodes = memoryLineageNodes(memory({ session_id: null }), null)
    expect(nodes[0]?.detail).toBe("No source session recorded")
  })

  it("summarises the live lineage and linkability", () => {
    const target = { id: "66666666-6666-4666-8666-666666666666", status: "active" as const, tombstoned: false }
    const summary = memoryLineageSummary(lineage({ superseded_by: target, merged_into: null }))
    expect(summary.supersededBy?.label).toBe("66666666…6666")
    expect(summary.hasLineage).toBe(true)
    expect(lineageTargetLinkable(target)).toBe(true)
    expect(lineageTargetLinkable({ ...target, tombstoned: true })).toBe(false)
    expect(lineageTargetLinkable({ ...target, status: "deleted" })).toBe(false)
  })

  it("exposes the proposed lineage only for the memory it names", () => {
    expect(proposedLineage(fixtures.memoryLineage, fixtures.memoryContent.memory_id)).not.toBeNull()
    expect(proposedLineage(fixtures.memoryLineage, MEMORY)).toBeNull()
  })

  it("maps the primary supersession links and keeps a primary per direction", () => {
    const target = { id: "66666666-6666-4666-8666-666666666666", status: "active" as const, tombstoned: false }
    const edge = {
      memory_id: "77777777-7777-4777-8777-777777777777",
      relationship_type: "supersedes" as const,
      status: "superseded" as const,
      tombstoned: false,
      confidence: 0.9,
      created_at: "2026-11-24T11:42:12.000Z",
    }
    const relations = memoryLineageRelations(lineage({ superseded_by: target, replaces: [edge] }))
    expect(relations.map((relation) => relation.role)).toEqual(["Superseded by", "Supersedes"])
    expect(relations[0]?.id).toBe(target.id)
    expect(relations[0]?.linkable).toBe(true)
    expect(relations[1]?.label).toBe("77777777…7777")
    expect(relations[1]?.state).toBe("superseded")
    const tombstoned = memoryLineageRelations(
      lineage({ superseded_by: { ...target, tombstoned: true } }),
    )
    expect(tombstoned[0]?.linkable).toBe(false)
    expect(tombstoned[0]?.state).toBe("active · tombstoned")
  })

  it("filters lineage relations to supersedes edges in both directions", () => {
    const target = { id: "66666666-6666-4666-8666-666666666666", status: "active" as const, tombstoned: false }
    const base = {
      status: "superseded" as const,
      tombstoned: false,
      confidence: 0.9,
      created_at: "2026-11-24T11:42:12.000Z",
    }
    const contradicts = {
      ...base,
      memory_id: "aaaabbbb-aaaa-4aaa-8aaa-aaaabbbbaaaa",
      relationship_type: "contradicts" as const,
    }
    const supersedes = {
      ...base,
      memory_id: "77777777-7777-4777-8777-777777777777",
      relationship_type: "supersedes" as const,
    }
    const relations = memoryLineageRelations(
      lineage({
        superseded_by: target,
        replaced_by: [contradicts, supersedes],
        replaces: [contradicts, supersedes],
      }),
    )
    expect(relations.map((relation) => relation.role)).toEqual(["Superseded by", "Supersedes"])
    expect(relations[0]?.id).toBe(target.id)
    expect(relations[1]?.id).toBe(supersedes.memory_id)

    const withoutPointer = memoryLineageRelations(
      lineage({ replaced_by: [contradicts, supersedes], replaces: [contradicts] }),
    )
    expect(withoutPointer.map((relation) => relation.role)).toEqual(["Superseded by"])
    expect(withoutPointer[0]?.id).toBe(supersedes.memory_id)
  })

  it("describes the origin column from served data and flags a proposed session", () => {
    const served = memoryLineageOrigin(memory(), null)
    expect(served.sessionLabel).toBe("session 88888888…8888")
    expect(served.sessionHref).toBe(`/sessions/${SESSION}`)
    expect(served.proposedSessionId).toBeNull()

    const missing = memoryLineageOrigin(memory({ session_id: null }), SESSION)
    expect(missing.sessionLabel).toBe("No source session recorded")
    expect(missing.sessionHref).toBeNull()
    expect(missing.proposedSessionLabel).toBe("session 88888888…8888")

    const servedWins = memoryLineageOrigin(memory(), SESSION)
    expect(servedWins.proposedSessionId).toBeNull()
  })

  it("describes the uses column from the served retrieval counter", () => {
    const used = memoryLineageUse(memory(), "/memories")
    expect(used.count).toBe(3)
    expect(used.label).toBe("3 recorded retrievals")
    expect(used.retrievalsHref).toBe(`/memories/${MEMORY}/retrievals`)
    expect(used.lastRetrievedLabel).toContain("Last ")

    const unused = memoryLineageUse(memory({ retrieval_count: 0, last_retrieved_at: null }), "/memories")
    expect(unused.label).toBe("No retrievals recorded")
    expect(unused.retrievalsHref).toBeNull()
    expect(unused.lastRetrievedLabel).toBeNull()
  })

  it("builds the lifecycle chain from source, changes and the record", () => {
    const steps = memoryLifecycleSteps(memory(), null)
    expect(steps.extraction.title).toBe("Extracted · confidence 0.80")
    expect(steps.extraction.sessionHref).toBe(`/sessions/${SESSION}`)
    expect(steps.extraction.createdAtLabel).toContain("UTC")
    expect(steps.relations).toEqual([])
    expect(steps.record.eyebrow).toBe(`${MEMORY} · active`)
    expect(steps.record.title).toBe("Factual memory")
    expect(steps.record.updatedLabel).toContain("UTC")
  })
})

describe("memory evidence", () => {
  it("calls a normal record accounted for without claiming delivery", () => {
    const verdict = memoryEvidenceVerdict(memory())
    expect(verdict.tone).toBe("healthy")
    expect(verdict.body).toContain("delivery, retention and erasure are not claimed")
  })

  it("raises attention for unredacted PII", () => {
    const verdict = memoryEvidenceVerdict(memory({ pii_detected: true, pii_redacted: false }))
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("This record holds unredacted PII")
  })

  it("reports a tombstoned record as unknown", () => {
    const verdict = memoryEvidenceVerdict(memory({ tombstoned: true }))
    expect(verdict.tone).toBe("unknown")
    expect(verdict.title).toBe("This memory is tombstoned")
  })
})
