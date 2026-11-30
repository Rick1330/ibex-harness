import { describe, expect, it } from "vitest"
import {
  PREVIEW_STATE_DEFAULT,
  PREVIEW_STATES,
  isPreviewState,
  isPreviewStateOverride,
  parsePreviewState,
} from "../app/lib/preview-state"

describe("preview design state", () => {
  it("defaults to the fixture and never invents a state", () => {
    expect(parsePreviewState(undefined)).toBe(PREVIEW_STATE_DEFAULT)
    expect(parsePreviewState("")).toBe("fixture")
    expect(parsePreviewState("boom")).toBe("fixture")
    expect(parsePreviewState(["error"])).toBe("fixture")
    expect(parsePreviewState(7)).toBe("fixture")
  })

  it("accepts every declared state and nothing else", () => {
    for (const state of PREVIEW_STATES) {
      expect(parsePreviewState(state)).toBe(state)
      expect(isPreviewState(state)).toBe(true)
    }
    expect(isPreviewState("Fixture")).toBe(false)
    expect(isPreviewState(null)).toBe(false)
  })

  it("treats only the fixture as the un-overridden state", () => {
    expect(isPreviewStateOverride("fixture")).toBe(false)
    for (const state of PREVIEW_STATES.filter((candidate) => candidate !== "fixture")) {
      expect(isPreviewStateOverride(state)).toBe(true)
    }
  })
})
