import { describe, expect, it } from "vitest"
import {
  BUDGET_FIXTURE,
  budgetWindowData,
  readLiveBudgetSurface,
  type BudgetAgentRow,
} from "../app/lib/budget-content"
import {
  BUDGET_BURN_X_TICKS,
  BUDGET_BURN_Y_TICKS,
  BUDGET_AMOUNT_CELLS,
  budgetBurnLabel,
  budgetHeadroomUsd,
  budgetRowViews,
  budgetState,
  budgetTotals,
  budgetUsd,
  budgetUsedPercent,
  burnIsOverPace,
  clearedBudgetQuery,
  filterBudgetRows,
} from "../app/lib/budget-detail"
import { parseBudgetQuery } from "../app/lib/govern-query"

const row = (patch: Partial<BudgetAgentRow> = {}): BudgetAgentRow => ({
  id: "bud_test",
  agent: "Test agent",
  initial: "T",
  period: "Nov 2026",
  committedUsd: 500,
  reservedUsd: 0,
  limitUsd: 1000,
  ...patch,
})

describe("budget percentages", () => {
  it("derives the share from committed plus held, not from a stored percent", () => {
    expect(budgetUsedPercent(row({ committedUsd: 1204, reservedUsd: 172, limitUsd: 1600 }))).toBeCloseTo(86, 5)
    expect(budgetUsedPercent(row({ committedUsd: 500, reservedUsd: 0, limitUsd: 0 }))).toBe(0)
  })

  it("matches the board's five states", () => {
    expect(budgetRowViews(BUDGET_FIXTURE.current.agents).map((view) => view.usedLabel)).toEqual([
      "86%",
      "61%",
      "44%",
      "92%",
      "23%",
    ])
    expect(budgetRowViews(BUDGET_FIXTURE.current.agents).map((view) => view.stateLabel)).toEqual([
      "near limit",
      "ok",
      "ok",
      "near limit",
      "ok",
    ])
  })

  it("marks a scope over its ceiling only at or past 100%", () => {
    expect(budgetState(row({ committedUsd: 849, limitUsd: 1000 }))).toBe("ok")
    expect(budgetState(row({ committedUsd: 850, limitUsd: 1000 }))).toBe("near_limit")
    expect(budgetState(row({ committedUsd: 999, limitUsd: 1000 }))).toBe("near_limit")
    expect(budgetState(row({ committedUsd: 1000, limitUsd: 1000 }))).toBe("over_limit")
    expect(budgetState(row({ committedUsd: 1200, limitUsd: 1000 }))).toBe("over_limit")
  })

  it("never reports negative headroom", () => {
    expect(budgetHeadroomUsd(row({ committedUsd: 1200, reservedUsd: 100, limitUsd: 1000 }))).toBe(0)
    expect(budgetHeadroomUsd(row({ committedUsd: 400, reservedUsd: 100, limitUsd: 1000 }))).toBe(500)
  })

  it("flags only the over-limit row as over budget", () => {
    const views = budgetRowViews([row(), row({ id: "bud_over", committedUsd: 1100 })])
    expect(views.map((view) => view.overBudget)).toEqual([false, true])
    expect(views.map((view) => view.stateTone)).toEqual(["ok", "crit"])
  })
})

describe("budget totals and windows", () => {
  it("sums the window it is given", () => {
    const totals = budgetTotals(BUDGET_FIXTURE.current.agents)
    expect(totals.agents).toBe(5)
    expect(totals.limit).toBe(4400)
    expect(totals.committed).toBe(2551)
    expect(totals.reserved).toBe(376)
    expect(totals.nearLimit).toBe(2)
    expect(totals.overLimit).toBe(0)
  })

  it("serves the previous window as a closed set with no holds", () => {
    const previous = budgetWindowData(BUDGET_FIXTURE, "previous")
    expect(previous.label).toBe("Oct 2026")
    expect(previous.agents.every((entry) => entry.reservedUsd === 0)).toBe(true)
    expect(budgetWindowData(BUDGET_FIXTURE, "current").label).toBe("Nov 2026")
  })

  it("formats money without inventing cents", () => {
    expect(budgetUsd(1204)).toBe("$1,204")
    expect(budgetUsd(2.22)).toBe("$2")
  })

  it("renders the open holds under Reserved, not the settled spend", () => {
    const [first] = budgetRowViews(BUDGET_FIXTURE.current.agents)
    expect(first).toBeDefined()
    expect(BUDGET_AMOUNT_CELLS.reserved(first!)).toBe(first!.reservedLabel)
    expect(BUDGET_AMOUNT_CELLS.reserved(first!)).not.toBe(first!.committedLabel)
    expect(BUDGET_AMOUNT_CELLS.reserved(first!)).toBe(budgetUsd(BUDGET_FIXTURE.current.agents[0]!.reservedUsd))
    expect(BUDGET_AMOUNT_CELLS.limit(first!)).toBe(first!.limitLabel)
  })
})

describe("budget filtering", () => {
  it("narrows by agent name and keeps every row for an empty query", () => {
    expect(filterBudgetRows(BUDGET_FIXTURE.current.agents, "billing").map((entry) => entry.agent)).toEqual([
      "Billing Helper",
    ])
    expect(filterBudgetRows(BUDGET_FIXTURE.current.agents, "   ")).toHaveLength(5)
    expect(filterBudgetRows(BUDGET_FIXTURE.current.agents, "nothing")).toHaveLength(0)
  })
})

describe("budget query bar", () => {
  it("clears the filter when the reader empties the bar", () => {
    const state = parseBudgetQuery({ q: "billing", window: "previous" })
    expect(state.q).toBe("billing")

    const cleared = clearedBudgetQuery(state)
    expect(cleared.q).toBe("")
    expect(cleared.window).toBe("previous")
    expect(filterBudgetRows(BUDGET_FIXTURE.current.agents, cleared.q)).toHaveLength(5)
  })
})

describe("budget burn chart", () => {
  it("plots one hourly value per bucket and states the pace", () => {
    expect(BUDGET_FIXTURE.burn.seriesUsdPerHour).toHaveLength(24)
    expect(BUDGET_BURN_Y_TICKS.map((tick) => tick.value)).toEqual([55, 41, 27, 14, 0])
    expect(BUDGET_BURN_X_TICKS).toHaveLength(5)
    const label = budgetBurnLabel(BUDGET_FIXTURE.burn)
    expect(label).toContain("24 hourly buckets")
    expect(label).toContain("limit pace")
  })

  it("keeps every plotted hour above the limit pace in this fixture", () => {
    expect(burnIsOverPace(BUDGET_FIXTURE.burn)).toBe(true)
    expect(
      burnIsOverPace({ ...BUDGET_FIXTURE.burn, seriesUsdPerHour: [1, 2, 3], paceUsdPerHour: 2.22 }),
    ).toBe(false)
  })
})

describe("budget live read", () => {
  it("fails closed because no route is served", async () => {
    await expect(readLiveBudgetSurface()).rejects.toThrow(/design-only/)
  })
})
