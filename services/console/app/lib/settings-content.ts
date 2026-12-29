import { z } from "zod"
import { useSurfaceData, type SurfaceData } from "@/lib/surface-data"
import {
  SETTINGS_AGENT_DEFAULTS,
  SETTINGS_AUTHORITY,
  SETTINGS_DANGER,
  SETTINGS_ENVIRONMENTS,
  SETTINGS_EVIDENCE,
  SETTINGS_ORGANIZATION,
  SETTINGS_ORIGINS,
  SETTINGS_PRIVACY,
  SETTINGS_RETENTION,
  SETTINGS_SECTIONS,
  type SettingsSection,
} from "@/lib/settings-preview"

/**
 * The Settings surface (board 40), as a proposed read.
 *
 * `operator.settings.read` is the intended contract. `shared/operator/surfaces.ts`
 * records `/settings` as a preview surface with no served route, so the seam
 * returns this labelled fixture and `readLive` throws. The fixture is the
 * board's own effective-state readout, not an editor: every value is a string
 * that says what is in force, and no control on the page can change it.
 *
 * The shape is a list of section groups because the page renders the sections of
 * the active category together — the board's right column. Each group carries
 * its id from `SETTINGS_SECTIONS`, so a group cannot be rendered under the wrong
 * heading.
 */

export const SETTINGS_SURFACE_KEY = "settings" as const
export const SETTINGS_READ_CONTRACT = "operator.settings.read"

const SettingsValue = z.object({
  label: z.string().min(1),
  hint: z.string().min(1).optional(),
  value: z.string().min(1),
  mono: z.boolean().optional(),
  tone: z.enum(["default", "ok", "warn", "crit", "muted", "neutral"]).optional(),
  /** Who owns the value and when it last changed, where the fixture records it. */
  owner: z.string().min(1).optional(),
  changedAt: z.string().min(1).optional(),
  audit: z.string().min(1).optional(),
})

export type SettingsValue = z.infer<typeof SettingsValue>

const SettingsGap = z.object({
  label: z.string().min(1),
  reason: z.string().min(1),
  source: z.string().min(1),
})

export type SettingsGap = z.infer<typeof SettingsGap>

const SettingsGroup = z.object({
  id: z.enum(SETTINGS_SECTIONS),
  title: z.string().min(1),
  /** The limitation that qualifies the rows, rendered above them as a note. */
  constraint: z.string().min(1).optional(),
  rows: z.array(SettingsValue),
  gaps: z.array(SettingsGap).optional(),
})

export type SettingsGroup = z.infer<typeof SettingsGroup>

export const ProposedSettingsRead = z.object({
  schema_version: z.literal("operator.settings.v1"),
  observed_at: z.string().datetime({ offset: true }),
  scope: z.string().min(1),
  groups: z.array(SettingsGroup).min(1),
})

export type ProposedSettingsRead = z.infer<typeof ProposedSettingsRead>

const fromRows = (rows: { label: string; value: string; hint: string; owner: string; changedAt: string; audit?: string }[]): SettingsValue[] =>
  rows.map((row) => ({
    label: row.label,
    hint: row.hint,
    value: row.value,
    owner: row.owner,
    changedAt: row.changedAt,
    ...(row.audit ? { audit: row.audit } : {}),
  }))

const DANGER_ROWS: SettingsValue[] = SETTINGS_DANGER.map((row) => ({
  label: row.label,
  hint: row.reason,
  value: "Disabled",
  tone: "crit",
}))

const AUTHORITY_ROWS: SettingsValue[] = SETTINGS_AUTHORITY.map((row) => ({
  label: row.label,
  hint: row.detail,
  value: row.value,
  tone: row.tone,
}))

const NOTIFICATION_ROWS: SettingsValue[] = [
  { label: "Capture incomplete", value: "in-console banner only", hint: "Evidence capture that stops short is surfaced on the Evidence page." },
  { label: "Delivery poisoned", value: "in-console banner only", hint: "A poisoned delivery is listed on Evidence › Deliveries." },
  { label: "Erasure failed", value: "in-console banner only", hint: "A failed erasure keeps its receipt and stays visible until it is re-run." },
]

const PRIVACY_BOARD_ROWS: SettingsValue[] = [
  { label: "Capture policy", value: "metadata_only (org default)", mono: true },
  { label: "Content reveal", value: "owners and security reviewers" },
  { label: "Reveal reason required", value: "yes · audited" },
  { label: "PII redaction", value: "email, phone, card number" },
]

/**
 * The fixture the seam returns. It is typed against `ProposedSettingsRead` and
 * parsed in a unit test, so a value that drifts from the schema fails CI rather
 * than a page.
 */
export const SETTINGS_FIXTURE: ProposedSettingsRead = {
  schema_version: "operator.settings.v1",
  observed_at: "2026-11-02T09:00:00Z",
  scope: "org_demo_42 · organization",
  groups: [
    {
      id: "organization",
      title: "Organization",
      rows: [
        { label: "Name", value: SETTINGS_ORGANIZATION[0]?.value ?? "Ibex Demo", mono: true },
        { label: "Organization id", value: "org_demo_42", mono: true },
        { label: "Region", value: "eu-central", mono: true },
        { label: "Console version", value: "0.14.2 · contract set 2026-11", mono: true },
        { label: "Mode", value: "local · provisional", mono: true },
      ],
    },
    {
      id: "environments",
      title: "Environments",
      rows: SETTINGS_ENVIRONMENTS.map((environment) => ({
        label: environment.name,
        hint: environment.traffic,
        value: environment.state,
        tone: environment.state === "active" ? ("ok" as const) : ("muted" as const),
        owner: environment.owner,
        changedAt: environment.changedAt,
      })),
    },
    {
      id: "agent-defaults",
      title: "Agent defaults",
      rows: fromRows(SETTINGS_AGENT_DEFAULTS),
    },
    {
      id: "data-mode",
      title: "Data mode",
      constraint: "The values below are the console's authority state, not organization settings.",
      rows: AUTHORITY_ROWS,
    },
    {
      id: "read-only",
      title: "Write boundary",
      constraint: "The enforced write boundary. Only agent lifecycle actions (activate, pause, archive) write; this surface and all other Console data routes remain read-only.",
      rows: AUTHORITY_ROWS,
    },
    {
      id: "retention",
      title: "Retention",
      constraint: "Separate windows for separate evidence. Analytics TTL is not canonical evidence retention.",
      rows: fromRows(SETTINGS_RETENTION),
    },
    {
      id: "privacy",
      title: "Privacy and redaction",
      rows: [...PRIVACY_BOARD_ROWS, ...fromRows(SETTINGS_PRIVACY)],
      gaps: [
        {
          label: "Edit these",
          reason: "this surface is read-only; change in the control plane",
          source: "operator.policies",
        },
      ],
    },
    {
      id: "evidence-relay",
      title: "Evidence and relay",
      constraint: "Canonical authority versus derived projection. A projection never certifies billing or deletion.",
      rows: [
        ...SETTINGS_EVIDENCE.map((item) => ({
          label: item.label,
          hint: item.detail,
          value: item.value,
          owner: item.owner,
          changedAt: item.changedAt,
        })),
        ...NOTIFICATION_ROWS,
      ],
      gaps: [
        {
          label: "Outbound notifications",
          reason: "delivery to email, chat, or a webhook needs a notifications contract; only in-console banners exist",
          source: "not exposed",
        },
      ],
    },
    {
      id: "display",
      title: "Display",
      // Local browser preferences. The view replaces these defaults with the
      // effective value at render time; no request is made to read them.
      rows: [
        { label: "Theme", value: "Dark" },
        { label: "Density", value: "Compact" },
        { label: "Time zone", value: "UTC" },
        { label: "Default time range", value: "Last 24 h" },
        { label: "Show message content when allowed", value: "Off · metadata_only" },
      ],
    },
    {
      id: "api-origin",
      title: "API and origin health",
      constraint: "The delivery path behind these settings. Reachability is not evidence certification.",
      rows: SETTINGS_ORIGINS.map((origin) => ({
        label: origin.name,
        hint: `${origin.endpoint} · ${origin.detail}`,
        value: origin.state,
        tone: origin.state === "degraded" ? ("warn" as const) : ("ok" as const),
      })),
    },
    {
      id: "danger-zone",
      title: "Danger zone",
      rows: DANGER_ROWS,
      gaps: [
        {
          label: "Destructive controls",
          reason: "no approval, rollback, and audit contract is connected, so no control is enabled",
          source: "operator.settings.write",
        },
      ],
    },
  ],
}

/**
 * The read a served route would perform. No route is served, so it throws; the
 * seam never calls it while the registry says `preview`.
 */
export async function readLiveSettings(): Promise<ProposedSettingsRead> {
  throw new Error(`${SETTINGS_READ_CONTRACT} is design-only: no operator route serves organization settings.`)
}

export function useSettingsSurface(): SurfaceData<ProposedSettingsRead> {
  return useSurfaceData<ProposedSettingsRead>({
    surfaceKey: SETTINGS_SURFACE_KEY,
    readLive: readLiveSettings,
    fixture: SETTINGS_FIXTURE,
  })
}

/** Groups keyed by section id, so the view cannot pair a group with the wrong heading. */
export function settingsGroupsById(read: ProposedSettingsRead): Map<SettingsSection, SettingsGroup> {
  return new Map(read.groups.map((group) => [group.id, group]))
}
