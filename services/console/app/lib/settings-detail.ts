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
  "read-only": "Read-only",
  retention: "Retention",
  privacy: "Privacy and redaction",
  "evidence-relay": "Evidence and relay",
  display: "Display",
  "api-origin": "API and origin health",
  "danger-zone": "Danger zone",
}

/** The board's marker beside a control that belongs to the control plane. */
export const CONTROL_PLANE_MARKER = "read-only here; change in the control plane"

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
 * The Display panel is a local-browser readout, so its values come from this
 * browser rather than from the fixture. The theme is the *effective* theme
 * (`system` resolves to the rendered one), and the content switch reports the
 * org default the console actually renders under: `metadata_only`, which is off.
 */
export function settingsDisplayRows(effectiveTheme: "light" | "dark"): SettingsValue[] {
  return [
    {
      label: "Theme",
      hint: "Saved in this browser. Presentation only; it never changes tenant scope.",
      value: effectiveTheme === "dark" ? "Dark" : "Light",
    },
    {
      label: "Density",
      hint: "The console renders compact rows: 36px in tables, 32px controls.",
      value: "Compact",
    },
    {
      label: "Time zone",
      hint: "Every timestamp on every page is rendered in UTC.",
      value: "UTC",
    },
    {
      label: "Default time range",
      hint: "The top bar's range; a page can narrow it, never widen what the read returned.",
      value: "Last 24 h",
    },
    {
      label: "Show message content when allowed",
      hint: "The org default is metadata_only, so message content is not shown on this surface. A per-agent full_content override is a capture-policy decision, not a display one.",
      value: "Off · metadata_only",
      tone: "muted",
    },
  ]
}

/** The identity rows the board's About panel carries, reused in the header readout. */
export const SETTINGS_HEADER_IDENTITY: SettingsValue[] = [
  { label: "Scope", value: "org_demo_42 · organization", mono: true },
  { label: "Mode", value: "local · read-only", mono: true },
  { label: "Contract set", value: "2026-11", mono: true },
]
