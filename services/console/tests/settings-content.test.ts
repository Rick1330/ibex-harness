import { describe, expect, it } from "vitest"

import { SETTINGS_SECTIONS } from "../app/lib/settings-preview"
import { ProposedSettingsRead, SETTINGS_FIXTURE, SETTINGS_READ_CONTRACT, settingsGroupsById } from "../app/lib/settings-content"
import {
  CONTROL_PLANE_MARKER,
  SETTINGS_SECTION_LABELS,
  settingsDisplayRows,
  settingsSectionLinks,
} from "../app/lib/settings-detail"

describe("settings proposed read", () => {
  it("parses the fixture against its proposed contract", () => {
    expect(ProposedSettingsRead.parse(SETTINGS_FIXTURE)).toEqual(SETTINGS_FIXTURE)
  })

  it("names the contract no route serves", () => {
    expect(SETTINGS_READ_CONTRACT).toBe("operator.settings.read")
  })

  it("has exactly one group per section, so no section renders under another heading", () => {
    const groups = settingsGroupsById(SETTINGS_FIXTURE)
    expect(groups.size).toBe(SETTINGS_SECTIONS.length)
    for (const section of SETTINGS_SECTIONS) {
      expect(groups.get(section)?.title, section).toBe(SETTINGS_SECTION_LABELS[section])
      expect(groups.get(section)?.rows.length, section).toBeGreaterThan(0)
    }
  })

  it("keeps the e2e-pinned constraint sentences in the fixture", () => {
    const groups = settingsGroupsById(SETTINGS_FIXTURE)
    expect(groups.get("retention")?.constraint).toBe(
      "Separate windows for separate evidence. Analytics TTL is not canonical evidence retention.",
    )
    expect(groups.get("evidence-relay")?.constraint).toBe(
      "Canonical authority versus derived projection. A projection never certifies billing or deletion.",
    )
    expect(groups.get("api-origin")?.constraint).toBe(
      "The delivery path behind these settings. Reachability is not evidence certification.",
    )
    expect(groups.get("read-only")?.constraint).toBe(
      "The enforced write boundary. Only agent lifecycle actions (activate, pause, archive) write; this surface and all other Console data routes remain read-only.",
    )
  })

  it("marks the control plane where the board does, and nowhere it does not", () => {
    const groups = settingsGroupsById(SETTINGS_FIXTURE)
    const gapsWith = (section: (typeof SETTINGS_SECTIONS)[number]) =>
      (groups.get(section)?.gaps ?? []).map((gap) => gap.label)

    expect(gapsWith("privacy")).toEqual(["Edit these"])
    expect(groups.get("privacy")?.gaps?.[0]?.reason).toBe(CONTROL_PLANE_MARKER)
    expect(gapsWith("evidence-relay")).toEqual(["Outbound notifications"])
    expect(gapsWith("danger-zone")).toEqual(["Destructive controls"])
    expect(gapsWith("organization")).toEqual([])
    expect(gapsWith("display")).toEqual([])
  })

  it("keeps the rows the settings e2e asserts", () => {
    const privacy = settingsGroupsById(SETTINGS_FIXTURE).get("privacy")
    expect(privacy?.rows.some((row) => row.label === "Presidio · enabled")).toBe(false)
    expect(privacy?.rows.some((row) => row.value === "Presidio · enabled")).toBe(true)
    expect(privacy?.rows.some((row) => row.label === "Active legal holds")).toBe(true)
    expect(settingsGroupsById(SETTINGS_FIXTURE).get("evidence-relay")?.rows.some((row) => row.label === "Delivery poisoned")).toBe(true)
  })
})

describe("settings readout helpers", () => {
  it("lists a category's sections in the order the category declares", () => {
    expect(settingsSectionLinks("data").map((link) => link.id)).toEqual([
      "retention",
      "privacy",
      "evidence-relay",
      "api-origin",
    ])
    expect(settingsSectionLinks("general").map((link) => link.id)).toEqual([
      "organization",
      "environments",
      "agent-defaults",
      "display",
    ])
    expect(settingsSectionLinks("access").map((link) => link.id)).toEqual(["data-mode", "read-only", "danger-zone"])
  })

  it("renders the effective display state, not an editable control", () => {
    const dark = settingsDisplayRows("dark")
    expect(dark.find((row) => row.label === "Theme")?.value).toBe("Dark")
    expect(settingsDisplayRows("light").find((row) => row.label === "Theme")?.value).toBe("Light")
    expect(settingsDisplayRows("system").find((row) => row.label === "Theme")?.value).toBe("System")
    // The org default is metadata_only, so content is off. The board's "On" is a
    // fixture value this console does not claim.
    expect(dark.find((row) => row.label === "Show message content when allowed")?.value).toBe("Off")
    expect(dark.find((row) => row.label === "Density")?.value).toBe("Compact")
    // The board draws the options as chips; the row model keeps them in order.
    expect(dark.find((row) => row.label === "Theme")?.options).toEqual(["Dark", "Light", "System"])
  })
})
