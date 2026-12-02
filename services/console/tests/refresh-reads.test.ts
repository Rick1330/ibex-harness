import { describe, expect, it, vi } from "vitest"

import { refreshExploreReads } from "../app/lib/explore-view"
import { refreshSessionListReads } from "../app/lib/session-view"

function refresher() {
  return { refresh: vi.fn(async () => undefined) }
}

describe("page refresh", () => {
  it("Explore re-reads the trace list, the agent page and the runs series", async () => {
    const traces = refresher()
    const agents = refresher()
    const series = refresher()

    await refreshExploreReads({ traces, agents, series })

    expect(traces.refresh).toHaveBeenCalledTimes(1)
    expect(agents.refresh).toHaveBeenCalledTimes(1)
    expect(series.refresh).toHaveBeenCalledTimes(1)
  })

  it("Sessions re-reads the session page, the agent page and the sessions series", async () => {
    const sessions = refresher()
    const agents = refresher()
    const series = refresher()

    await refreshSessionListReads({ sessions, agents, series })

    expect(sessions.refresh).toHaveBeenCalledTimes(1)
    expect(agents.refresh).toHaveBeenCalledTimes(1)
    expect(series.refresh).toHaveBeenCalledTimes(1)
  })

  it("keeps re-reading the rest when one read refuses", async () => {
    const traces = { refresh: vi.fn(async () => Promise.reject(new Error("trace read refused"))) }
    const agents = refresher()
    const series = refresher()

    await expect(refreshExploreReads({ traces, agents, series })).resolves.toBeUndefined()

    expect(agents.refresh).toHaveBeenCalledTimes(1)
    expect(series.refresh).toHaveBeenCalledTimes(1)
  })
})
