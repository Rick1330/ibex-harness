import {
  SETTINGS_CATEGORIES,
  firstSectionForCategory,
  nextSettingsCategory,
  settingsCategoryFor,
  type SettingsCategory,
  type SettingsSection,
} from "@/lib/settings-preview"
import type { SettingsValue } from "@/lib/settings-content"

/**
 * Presentation helpers for Settings (board 40).
 *
 * Pure and unit-tested: the section labels, the in-category navigation, and the
 * local display readout. The fixture itself lives in `settings-content.ts` and
 * reaches the view only through the seam; nothing here invents a value.
 */

export { SETTINGS_CATEGORIES, firstSectionForCategory, nextSettingsCategory, settingsCategoryFor }
export type { SettingsCategory, SettingsSection }

export const SETTINGS_SECTION_LABELS: Record<SettingsSection, string> = {
  organization: "Organization",
  environments: "Environments",
  "agent-defaults": "Agent defaults",
  "data-mode": "Data mode",
  "read-only": "Write boundary",
  retention: "Retention",
  privacy: "Privacy and redaction",
  "evidence-relay": "Evidence and relay",
  display: "Display",
  "api-origin": "API and origin health",
  "danger-zone": "Danger zone",
}

/** The board's marker beside a control that belongs to the control plane. */
export const CONTROL_PLANE_MARKER = "this surface is read-only; change in the control plane"

export type SettingsSectionLink = { id: SettingsSection; label: string }

/** The sections of one category, in the order the category declares them. */
export function settingsSectionLinks(category: SettingsCategory): SettingsSectionLink[] {
  const entry = SETTINGS_CATEGORIES.find((candidate) => candidate.id === category)
  if (!entry) return []
  return (entry.sections as readonly SettingsSection[]).map((section) => ({
    id: section,
    label: SETTINGS_SECTION_LABELS[section],
  }))
}

/**
 * The Display panel (board 40): the options the board draws as chips, with the
 * effective one marked. The theme is the *effective* theme the console is
 * rendering; the Display component replaces the Density row's chips with the
 * browser-local `Compact display` checkbox (localStorage, no server write);
 * zone and range are fixed by the console; the content row reports the org
 * default the console actually renders under — `metadata_only`, which is off.
 */
export type SettingsDisplayRow = {
  label: string
  /** Every option the board draws for this preference. */
  options: string[]
  /** The option in force in this browser. */
  value: string
}

export function settingsDisplayRows(effectiveTheme: "light" | "dark" | "system"): SettingsDisplayRow[] {
  const theme = effectiveTheme === "light" ? "Light" : effectiveTheme === "system" ? "System" : "Dark"
  return [
    { label: "Theme", options: ["Dark", "Light", "System"], value: theme },
    { label: "Density", options: ["Comfortable", "Compact"], value: "Compact" },
    { label: "Time zone", options: ["UTC", "Local"], value: "UTC" },
    { label: "Default time range", options: ["Last 24 h"], value: "Last 24 h" },
    { label: "Show message content when allowed", options: ["On", "Off"], value: "Off" },
  ]
}

/** The identity rows the board's About panel carries, reused in the header readout. */
export const SETTINGS_HEADER_IDENTITY: SettingsValue[] = [
  { label: "Scope", value: "org_demo_42 · organization", mono: true },
  { label: "Mode", value: "local · provisional", mono: true },
  { label: "Contract set", value: "2026-11", mono: true },
]
