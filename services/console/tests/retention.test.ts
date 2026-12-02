import { describe, expect, it } from "vitest"

import { hasRetentionGap, startsBeforeRetention } from "../app/lib/retention"

const FROM = "2026-11-23T12:00:00Z"

describe("retention coverage", () => {
  it("calls a window cut when retention begins after its requested start, even with no leading bucket", () => {
    const window = { from: FROM, coversFrom: "2026-11-23T13:00:00Z" }

    /* The API omits empty buckets, so every returned bucket can be covered
       while the leading hour was never read. */
    expect(startsBeforeRetention(window)).toBe(true)
    expect(hasRetentionGap(window, [{ covered: true }, { covered: true }])).toBe(true)
  })

  it("does not call a window cut when retention begins at or before its start", () => {
    expect(startsBeforeRetention({ from: FROM, coversFrom: FROM })).toBe(false)
    expect(startsBeforeRetention({ from: FROM, coversFrom: "2026-11-23T09:00:00Z" })).toBe(false)
    expect(hasRetentionGap({ from: FROM, coversFrom: FROM }, [{ covered: true }])).toBe(false)
  })

  it("ignores a series that reports no retention floor", () => {
    expect(hasRetentionGap({ from: FROM, coversFrom: null }, [{ covered: true }])).toBe(false)
  })

  it("still treats a returned bucket that predates retention as a gap", () => {
    /* A bucket can be aligned before `from`; retention then starts after that
       bucket but before the requested start. */
    expect(hasRetentionGap({ from: "2026-11-23T12:05:00Z", coversFrom: "2026-11-23T12:03:00Z" }, [
      { covered: false },
    ])).toBe(true)
  })
})
