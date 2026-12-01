import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import { ref } from "vue"

import { createReadFailureRecorder } from "../app/lib/read-failure"
import { describeSessionReadFailure, sessionAuthStatus, type SessionReadFailure } from "../app/lib/session-read"
import { emptyQueryState } from "../app/lib/query"
import {
  buildSessionRows,
  clearStatusFilter,
  filterSessionRowsByQuery,
  liveAfterQuery,
  parseSessionsView,
  serializeSessionsView,
  setSearchText,
  toggleFacetValue,
  type SessionRowContent,
} from "../app/lib/session-view"
import { OperatorAgentSchema, OperatorSessionRecordSchema } from "../shared/operator/contracts"
import type { LiveSessionQuery } from "../shared/operator/session-query"

/**
 * The Sessions index's two layers: the request the API is asked for, and the
 * failure the page holds while it answers.
 */

const AGENT = "33333333-3333-4333-8333-333333333333"
const ERRORS = "77777777-7777-4777-8777-777777777777"
const ACTIVE = "88888888-8888-4888-8888-888888888888"

const agent = OperatorAgentSchema.parse({
  id: AGENT,
  slug: "support-agent",
  name: "Support Agent",
  description: null,
  status: "active",
  default_provider: "openai",
  default_model: "gpt-4.1",
  tags: [],
  total_sessions: 2,
  total_memories: 0,
  total_tokens_used: 100,
  last_active_at: "2026-11-24T11:00:00.000Z",
  created_at: "2026-11-01T00:00:00.000Z",
  updated_at: "2026-11-24T11:00:00.000Z",
})

function session(id: string, status: "completed" | "error") {
  return OperatorSessionRecordSchema.parse({
    id,
    agent_id: AGENT,
    external_id: `ext-${id.slice(0, 4)}`,
    status,
    model: "gpt-4.1",
    provider: "openai",
    directive_version_id: null,
    turn_count: 2,
    total_input_tokens: 100,
    total_output_tokens: 200,
    total_latency_ms: 900,
    last_extracted_turn: 1,
    lifecycle_revision: 1,
    evidence_fence_version: 1,
    created_at: "2026-11-24T11:00:00.000Z",
    updated_at: "2026-11-24T11:46:00.000Z",
    completed_at: "2026-11-24T11:46:00.000Z",
  })
}

function built() {
  const content: SessionRowContent = {
    sessionId: ERRORS,
    title: "Checkout fails",
    snippet: "The card was declined.",
    tools: [],
    recalledCount: 0,
    recalls: [],
    calls: [],
    firstUserMessage: { content: "Checkout fails", at: "2026-11-24T11:41:03.000Z", redacted: false },
    lastAssistantMessage: { content: "Try again.", at: "2026-11-24T11:46:00.000Z", redacted: false },
    contentMode: "full_content",
    audited: true,
  }
  return buildSessionRows(
    [session(ERRORS, "error"), session(ACTIVE, "completed")],
    [agent],
    new Map([[ERRORS, content]]),
    "metadata_only",
    {},
    false,
  )
}

const AT_FIRST_PAGE: LiveSessionQuery = { agentId: null, status: null, cursor: "cursor-2", limit: 50 }

describe("the status facet and the cursor", () => {
  function statusQuery(value: string) {
    return toggleFacetValue(emptyQueryState(), "status", value, true)
  }

  it("drops the cursor when the request's status changes", () => {
    // Paginated to page 2 with no status, then selected "error": keeping
    // `cursor-2` would ask for errors *after* the second page of everything,
    // skipping every error newer than that cursor.
    const live = liveAfterQuery(AT_FIRST_PAGE, statusQuery("error"))
    expect(live.status).toBe("error")
    expect(live.cursor).toBeNull()
  })

  it("keeps the cursor for an edit that does not change what is read", () => {
    const filtered = { ...AT_FIRST_PAGE, status: "error" as const }
    // A search box edit keeps the clauses it was given, so the status survives.
    const sameStatus = liveAfterQuery(filtered, setSearchText(statusQuery("error"), "order"))
    expect(sameStatus.status).toBe("error")
    expect(sameStatus.cursor).toBe("cursor-2")
  })

  it("keeps the cursor when the status is unchanged but a filter is added", () => {
    const live = liveAfterQuery({ ...AT_FIRST_PAGE, status: "error" }, statusQuery("error"))
    expect(live.cursor).toBe("cursor-2")
  })

  it("resets the cursor on request even when nothing else changed", () => {
    expect(liveAfterQuery(AT_FIRST_PAGE, searchQuery(), { resetCursor: true }).cursor).toBeNull()
  })

  it("expresses only a single status in the request layer", () => {
    const two = toggleFacetValue(statusQuery("error"), "status", "active", true)
    const live = liveAfterQuery({ ...AT_FIRST_PAGE, status: "error" }, two)
    expect(live.status).toBeNull()
    expect(live.cursor).toBeNull()
  })
})

describe("removing the status filter", () => {
  it("removes the request field and the mirrored clause in one update", () => {
    // `/sessions?status=error` keeps the status in both layers: the field the
    // API reads, and the `status:` clause the token bar renders. Clearing only
    // the field left the clause filtering the page.
    const state = parseSessionsView({ status: "error" }, true)
    expect(state.live.status).toBe("error")
    expect(state.query.clauses).toEqual([{ type: "filter", field: "status", value: "error", wildcard: false, negated: false }])

    const cleared = clearStatusFilter(state.live, state.query)
    expect(cleared.live).toMatchObject({ status: null, cursor: null })
    expect(cleared.query.clauses).toEqual([])
  })

  it("changes the URL and the rows together", () => {
    const state = parseSessionsView({ status: "error", cursor: "cursor-2" }, true)
    const page = built()

    const before = filterSessionRowsByQuery(page.rows, page.predicates, state.query)
    expect(before.map((row) => row.id)).toEqual([ERRORS])
    expect(serializeSessionsView(state).toString()).toContain("status=error")

    const cleared = clearStatusFilter(state.live, state.query)
    const after = filterSessionRowsByQuery(page.rows, page.predicates, cleared.query)
    expect(after.map((row) => row.id).sort()).toEqual([ACTIVE, ERRORS].sort())

    const url = serializeSessionsView({ live: cleared.live, query: cleared.query }).toString()
    expect(url).not.toContain("status=error")
    expect(url).not.toContain("cursor=")
    expect(url).not.toContain("status%3Aerror")
  })
})

describe("the saved read failure", () => {
  const UNAUTHORISED = {
    statusCode: 401,
    data: { error: { code: "unauthenticated", message: "An operator session is required" } },
  }

  /**
   * The page's read path, in the same order the component runs it: record the
   * failure and rethrow, or clear it and return the page. The rethrow is what
   * `useSurfaceData` catches and reduces to a message, so it is swallowed here.
   */
  async function readSequence(attempts: Array<"401" | "page">): Promise<{
    failure: SessionReadFailure | null
    page: { data: string[] } | null
  }> {
    const failure = ref<SessionReadFailure | null>(null)
    const recorder = createReadFailureRecorder(failure, describeSessionReadFailure)
    let page: { data: string[] } | null = null
    for (const attempt of attempts) {
      try {
        if (attempt === "401") throw UNAUTHORISED
        page = { data: [ERRORS] }
        recorder.clear()
      } catch (error) {
        // The page records the failure and rethrows; the surface catches it.
        recorder.record(error)
      }
    }
    return { failure: failure.value, page }
  }

  it("classifies a refusal as a refusal", async () => {
    const { failure } = await readSequence(["401"])
    expect(sessionAuthStatus(failure)).toBe(401)
  })

  it("clears the refusal when the next read resolves", async () => {
    // The defect: a 401 recorded here stayed for the life of the session, so the
    // retry after signing in resolved and the list stayed behind `AuthVerdict`.
    const { failure, page } = await readSequence(["401", "page"])
    expect(sessionAuthStatus(failure)).toBeNull()
    expect(page?.data).toEqual([ERRORS])
  })

  it("keeps the last failure of a run that never resolves", async () => {
    const { failure, page } = await readSequence(["401", "401"])
    expect(sessionAuthStatus(failure)).toBe(401)
    expect(page).toBeNull()
  })
})

/**
 * The wiring above is the component's; these two checks are structural because
 * the read path lives in `<script setup>` and cannot be mounted in this suite.
 */
describe("the sessions view wires the lifecycle", () => {
  const source = readFileSync(
    path.join(import.meta.dirname, "../app/components/console/session/live/LiveSessionListView.vue"),
    "utf8",
  )
  const readPath = source.slice(source.indexOf("async function readSessions"), source.indexOf("const sessions = useSurfaceData"))

  it("clears and records through the recorder, never by assigning the ref", () => {
    expect(readPath).toContain("readFailure.clear()")
    expect(readPath).toContain("readFailure.record(error)")
    expect(readPath).not.toContain("failure.value =")
  })

  it("derives the verdict from the failure it holds now", () => {
    expect(source).toContain("sessionAuthStatus(failure.value)")
  })
})

function searchQuery() {
  return setSearchText(emptyQueryState(), "order")
}
