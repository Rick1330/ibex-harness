import { describe, expect, it } from "vitest"

import { pointStatus } from "../app/lib/point-status"

const OBSERVED = "2026-11-23T18:00:00Z"

describe("point status", () => {
  it("reports a bucket that has not elapsed yet as still open", () => {
    expect(pointStatus({ at: "2026-11-23T17:30:00Z", complete: false }, { bucket: "1h", observedAt: OBSERVED })).toBe(
      "still-open",
    )
  })

  it("reports a finished clipped bucket as partial, not still open", () => {
    expect(pointStatus({ at: "2026-11-23T12:05:00Z", complete: false }, { bucket: "1h", observedAt: OBSERVED })).toBe(
      "partial",
    )
  })

  it("reports a fully counted bucket as complete", () => {
    expect(pointStatus({ at: "2026-11-23T12:00:00Z", complete: true }, { bucket: "1h", observedAt: OBSERVED })).toBe(
      "complete",
    )
  })

  it("treats a point before covers_from as partial even when the API marks it complete", () => {
    expect(
      pointStatus(
        { at: "2026-11-23T12:00:00Z", complete: true },
        { bucket: "1h", observedAt: OBSERVED, coversFrom: "2026-11-23T13:00:00Z" },
      ),
    ).toBe("partial")
  })

  it("cannot claim still open without an observed_at, so it falls back to the API flag", () => {
    expect(pointStatus({ at: "2026-11-23T17:30:00Z", complete: false }, { bucket: "1h", observedAt: null })).toBe(
      "partial",
    )
  })

  it("steps by the width the contract reports", () => {
    expect(
      pointStatus(
        { at: "2026-11-23T17:45:00Z", complete: true },
        { bucket: "15m", observedAt: "2026-11-23T18:00:00Z" },
      ),
    ).toBe("complete")
  })
})
