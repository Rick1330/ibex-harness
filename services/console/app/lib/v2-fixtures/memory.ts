import type {
  ProposedMemoryContent,
  ProposedMemoryEvent,
  ProposedMemoryLineage,
  ProposedRetrieval,
} from "@/lib/v2-contracts"

/**
 * Labelled fixtures for the proposed memory contracts.
 *
 * The memory is a preference written during the Session 7c3f9e21 reroute, then
 * updated once and recalled twice. Counters and lifecycle labels match the boards;
 * no real tenant data.
 */
export const memoryContentFixture: ProposedMemoryContent = {
  memory_id: "mem_d2f79fa2",
  kind: "preference",
  state: "active",
  content: "Prefers parcels rerouted to the office address on weekdays.",
  content_captured: true,
  content_mode: "full_content",
  quarantined_for_injection: false,
  confidence: 0.93,
  created_at: "2026-11-24T11:42:12Z",
  updated_at: "2026-11-24T11:44:03Z",
  redactions: [
    {
      path: "content.pii.address",
      rule: "presidio.location",
      count: 1,
    },
  ],
}

export const memoryEventsFixture: ProposedMemoryEvent[] = [
  {
    event_id: "mev_d2f79fa2_extracted",
    memory_id: "mem_d2f79fa2",
    type: "extracted",
    at: "2026-11-24T11:42:12Z",
    origin_session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
    origin_run_id: "run_77b032",
    note: "Extracted from turn 2.",
  },
  {
    event_id: "mev_d2f79fa2_inserted",
    memory_id: "mem_d2f79fa2",
    type: "inserted",
    at: "2026-11-24T11:42:13Z",
    origin_session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
    origin_run_id: "run_77b032",
    note: null,
  },
  {
    event_id: "mev_d2f79fa2_updated",
    memory_id: "mem_d2f79fa2",
    type: "updated",
    at: "2026-11-24T11:44:03Z",
    origin_session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
    origin_run_id: "run_77b034",
    note: "Narrowed to weekdays.",
  },
]

export const memoryLineageFixture: ProposedMemoryLineage = {
  memory_id: "mem_d2f79fa2",
  supersedes: null,
  merged_into: null,
  events: memoryEventsFixture,
}

export const retrievalListFixture: ProposedRetrieval[] = [
  {
    retrieval_id: "ret_7c3f9e21_1",
    memory_id: "mem_d2f79fa2",
    session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
    turn_index: 0,
    at: "2026-11-24T11:41:02Z",
    rank: 1,
    score: 0.91,
    injected: true,
    tokens: 24,
  },
  {
    retrieval_id: "ret_7c3f9e21_2",
    memory_id: "mem_d2f79fa2",
    session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
    turn_index: 1,
    at: "2026-11-24T11:42:10Z",
    rank: 1,
    score: 0.88,
    injected: true,
    tokens: 24,
  },
  {
    retrieval_id: "ret_1b72d0a9_1",
    memory_id: "mem_d2f79fa2",
    session_id: "1b72d0a9-3c4d-4e5f-8a9b-0c1d2e3f4a5b",
    turn_index: 0,
    at: "2026-11-24T11:50:44Z",
    rank: 2,
    score: 0.64,
    injected: false,
    tokens: 24,
  },
]
