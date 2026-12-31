import { describe, expect, it } from "vitest"

import { parseSettingsQuery, serializeSettingsQuery, settingsRouteQuery } from "../app/lib/settings-query"

describe("settings route query", () => {
  it("serializes the default section to no field", () => {
    expect(serializeSettingsQuery("organization").toString()).toBe("")
    expect(settingsRouteQuery("organization", {})).toEqual({})
  })

  it("serializes a non-default section and preserves a string preview state", () => {
    expect(serializeSettingsQuery("data-mode").toString()).toBe("section=data-mode")
    expect(settingsRouteQuery("data-mode", { state: "empty" })).toEqual({
      section: "data-mode",
      state: "empty",
    })
  })

  it("keeps a string state on the default section and omits null or repeated state values", () => {
    expect(settingsRouteQuery("organization", { state: "error" })).toEqual({ state: "error" })
    expect(settingsRouteQuery("organization", { state: null })).toEqual({})
    expect(settingsRouteQuery("organization", { state: ["empty", "error"] })).toEqual({})
  })

  it("parses only known sections and falls back to the default", () => {
    expect(parseSettingsQuery({ section: "privacy" })).toBe("privacy")
    expect(parseSettingsQuery({ section: "unknown" })).toBe("organization")
  })
})
