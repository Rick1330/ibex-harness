import { describe, expect, it } from "vitest"

import {
  contentModeLabel,
  DEFAULT_TIME_RANGE,
  LIVE_TAIL_ORDER,
  liveTailView,
  nextLiveTail,
  TIME_RANGE_PRESETS,
  timeRangeLabel,
} from "../app/lib/shell-state"

describe("live tail state", () => {
  it("cycles through all three states", () => {
    expect(nextLiveTail("off")).toBe("live")
    expect(nextLiveTail("live")).toBe("paused")
    expect(nextLiveTail("paused")).toBe("off")
  })

  it("returns to the starting state after a full cycle", () => {
    const start = "off"
    let state = start
    for (let step = 0; step < LIVE_TAIL_ORDER.length; step += 1) state = nextLiveTail(state)
    expect(state).toBe(start)
  })

  it("names the current state and the next action", () => {
    expect(liveTailView("off", true).ariaLabel).toBe("Live tail: off. Start the tail.")
    expect(liveTailView("live", true).ariaLabel).toBe("Live tail: live. Pause the tail.")
    expect(liveTailView("paused", true).ariaLabel).toBe("Live tail: paused. Stop the tail.")
  })

  it("never shows a pulse without a stream", () => {
    for (const state of LIVE_TAIL_ORDER) {
      const view = liveTailView(state, false)
      expect(view.pulse).toBe(false)
      expect(view.tone).toBe("neutral")
      expect(view.ariaLabel).toContain("no stream connected")
    }
  })

  it("marks live as the only pulsing, ok-toned state", () => {
    expect(liveTailView("live", true)).toMatchObject({ tone: "ok", pulse: true })
    expect(liveTailView("off", true)).toMatchObject({ tone: "neutral", pulse: false })
    expect(liveTailView("paused", true)).toMatchObject({ tone: "warn", pulse: false })
  })
})

describe("time range", () => {
  it("labels every preset with the board's copy", () => {
    expect(timeRangeLabel("24h")).toBe("Last 24 h")
    expect(TIME_RANGE_PRESETS.map((preset) => preset.value)).toEqual(["15m", "1h", "24h", "7d", "30d"])
    expect(DEFAULT_TIME_RANGE).toBe("24h")
  })

  it("falls back to the raw value for an unknown preset", () => {
    expect(timeRangeLabel("custom:2026-11-01..2026-11-02")).toBe("custom:2026-11-01..2026-11-02")
  })
})

describe("content mode chip", () => {
  it("labels metadata-only as the org default", () => {
    expect(contentModeLabel("metadata_only", true)).toBe("Content: metadata only")
  })

  it("labels full content with the audit suffix", () => {
    expect(contentModeLabel("full_content", true)).toBe("Content: full, audited")
    expect(contentModeLabel("full_content", false)).toBe("Content: full")
  })
})
