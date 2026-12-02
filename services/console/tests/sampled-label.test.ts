import { describe, expect, it } from "vitest"

import { sampledLabel } from "../app/lib/sampled-label"

describe("sampled label", () => {
  it("renders the API's reason beside the status, verbatim", () => {
    expect(sampledLabel({ sampled: true, sampleReason: "bucket widened 15m to 1h" })).toBe(
      "downsampled · bucket widened 15m to 1h",
    )
  })

  it("keeps the plain word when the API did not say why", () => {
    expect(sampledLabel({ sampled: true, sampleReason: null })).toBe("downsampled")
  })

  it("says nothing for a read that was not sampled", () => {
    expect(sampledLabel({ sampled: false, sampleReason: null })).toBeNull()
    expect(sampledLabel(null)).toBeNull()
    expect(sampledLabel(undefined)).toBeNull()
  })
})
