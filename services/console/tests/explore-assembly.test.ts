import { describe, expect, it } from "vitest"
import {
  assemblyStageShare,
  assemblyStages,
  buildAssemblyStageRows,
  type AssemblySummary,
} from "../app/lib/explore-assembly"

const summary = (overrides: Partial<AssemblySummary> = {}): AssemblySummary => ({
  budget_calculation_ms: 2,
  directive_load_ms: 4,
  hot_memory_retrieval_ms: 21,
  cold_memory_retrieval_ms: 8,
  ranking_ms: 6,
  packing_ms: 5,
  formatting_ms: 3,
  total_ms: 49,
  candidates_evaluated: 18,
  ...overrides,
})

describe("explore run assembly rows", () => {
  it("returns no rows without assembly data", () => {
    expect(assemblyStages(null)).toEqual([])
    expect(assemblyStages(undefined)).toEqual([])
    expect(buildAssemblyStageRows(null)).toEqual([])
    expect(buildAssemblyStageRows(undefined)).toEqual([])
  })

  it("builds one row per recorded stage with its meaning and share", () => {
    const rows = buildAssemblyStageRows(summary())
    expect(rows).toHaveLength(8)
    expect(rows[0]).toMatchObject({
      key: "budget",
      label: "Budget calculation",
      recorded: "2 ms",
      share: "4.1%",
    })
    expect(rows[0]?.meaning).toBe("Sizing the context window before anything was retrieved.")
    expect(rows[6]).toMatchObject({ key: "formatting", recorded: "3 ms", share: "6.1%" })
    expect(rows[6]?.total).toBeUndefined()
  })

  it("keeps the summed row last and reports its own sum separately from total_ms", () => {
    // Stages add up to 2+4+21+8+6+5+3 = 49 ms; report a total that differs from the sum.
    const rows = buildAssemblyStageRows(summary({ total_ms: 60 }))
    const last = rows.at(-1)
    expect(last).toEqual({
      key: "stages-summed",
      label: "Stages summed",
      recorded: "49 ms",
      share: "reported total 60 ms",
      total: true,
    })
    expect(rows.slice(0, -1).every((row) => row.total === undefined)).toBe(true)
    // Shares are computed against the reported total, not the sum.
    expect(rows[2]?.share).toBe("35.0%")
  })

  it("shows the summed row as not recorded when total_ms is absent", () => {
    const rows = buildAssemblyStageRows(summary({ total_ms: null as unknown as number }))
    expect(rows.at(-1)).toMatchObject({
      key: "stages-summed",
      recorded: "49 ms",
      share: "reported total Not recorded",
    })
    // A missing reported total makes per-stage shares unavailable rather than 0%.
    expect(rows[0]?.share).toBe("—")
  })

  it("formats a share against a positive reported total", () => {
    expect(assemblyStageShare(49, 49)).toBe("100.0%")
    expect(assemblyStageShare(1, 0)).toBe("—")
    expect(assemblyStageShare(1, null)).toBe("—")
  })
})
