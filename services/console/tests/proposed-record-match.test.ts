import { describe, expect, it } from "vitest"

import {
  AGENT_ACTIVITY_FIXTURE,
  AGENT_CONFIGURATION_FIXTURE,
  AGENT_DIRECTIVE_FIXTURE,
  proposedActivityForRecord,
  proposedAgentCovers,
  proposedConfigurationForRecord,
  proposedDirectiveForRecord,
} from "../app/lib/agent-content"
import {
  memoryRetrievalRows,
  proposedMemoryForRecord,
  retrievalSeries,
  type ProposedMemoryBundle,
} from "../app/lib/memory-content"
import { memoryEventRows } from "../app/lib/memory-detail"
import { fixtures } from "../app/lib/v2-fixtures"

/**
 * The proposed contracts each name one record: one memory (`mem_d2f79fa2`) and one
 * agent (`support-concierge`). A detail tab shows a live record, so the two
 * identifiers usually differ, and rendering the sample beside it would present
 * another record's content as this one's. These tests pin the rule that decides:
 * a contract that does not name the record on screen contributes no rows at all.
 */

const PROPOSED_MEMORY = fixtures.memoryContent.memory_id
const OTHER_MEMORY = "mem_0a1b2c3d"
const PROPOSED_AGENT = "support-concierge"
const OTHER_AGENT = "support-agent"

const bundle: ProposedMemoryBundle = {
  content: fixtures.memoryContent,
  events: fixtures.memoryEvents,
  retrievals: fixtures.retrievals,
  lineage: fixtures.memoryLineage,
}

describe("proposed memory contract scoped to the record", () => {
  it("yields no content and no rows for a different memory", () => {
    const view = proposedMemoryForRecord(bundle, OTHER_MEMORY)
    expect(view.matched).toBe(false)
    expect(view.content).toBeNull()
    expect(view.lineage).toBeNull()
    expect(memoryEventRows(view.events, OTHER_MEMORY)).toEqual([])
    expect(memoryRetrievalRows(view.retrievals, OTHER_MEMORY)).toEqual([])
    expect(retrievalSeries(view.retrievals, OTHER_MEMORY, 30).buckets).toEqual([])
  })

  it("passes the contract through for the memory it names", () => {
    const view = proposedMemoryForRecord(bundle, PROPOSED_MEMORY)
    expect(view.matched).toBe(true)
    expect(view.content?.memory_id).toBe(PROPOSED_MEMORY)
    expect(memoryEventRows(view.events, PROPOSED_MEMORY).length).toBeGreaterThan(0)
    expect(memoryRetrievalRows(view.retrievals, PROPOSED_MEMORY).length).toBeGreaterThan(0)
    expect(retrievalSeries(view.retrievals, PROPOSED_MEMORY, 30).buckets).toHaveLength(30)
  })

  it("withholds the contract while no record is loaded", () => {
    expect(proposedMemoryForRecord(bundle, null).matched).toBe(false)
    expect(proposedMemoryForRecord(bundle, "").matched).toBe(false)
  })
})

describe("proposed agent contracts scoped to the agent", () => {
  it("yields no rows for a different agent", () => {
    expect(proposedActivityForRecord(AGENT_ACTIVITY_FIXTURE, OTHER_AGENT)).toBeNull()
    expect(proposedDirectiveForRecord(AGENT_DIRECTIVE_FIXTURE, OTHER_AGENT)).toBeNull()
    expect(proposedConfigurationForRecord(AGENT_CONFIGURATION_FIXTURE, OTHER_AGENT)).toBeNull()
    expect(proposedAgentCovers(AGENT_CONFIGURATION_FIXTURE, null)).toBe(false)
    expect(proposedAgentCovers(AGENT_CONFIGURATION_FIXTURE, "")).toBe(false)
  })

  it("yields the contract's rows for the agent it names", () => {
    const directive = proposedDirectiveForRecord(AGENT_DIRECTIVE_FIXTURE, PROPOSED_AGENT)
    const configuration = proposedConfigurationForRecord(AGENT_CONFIGURATION_FIXTURE, PROPOSED_AGENT)
    const activity = proposedActivityForRecord(AGENT_ACTIVITY_FIXTURE, PROPOSED_AGENT)
    expect(directive?.diff.length).toBeGreaterThan(0)
    expect(configuration?.temperature).toBe(AGENT_CONFIGURATION_FIXTURE.temperature)
    expect(activity?.sessions.length).toBeGreaterThan(0)
  })
})
