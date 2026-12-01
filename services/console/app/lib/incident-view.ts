import { formatGovernClock, formatGovernShortDate, formatGovernStamp, GOVERN_NOW } from "./govern-format"
import {
  INCIDENT_SEVERITIES,
  INCIDENT_SEVERITY_ORDER,
  INCIDENT_STATE_LABELS,
  INCIDENT_STATES,
  incidents as incidentFixtures,
  incidentMatches,
  incidentOwners,
  isOpenIncident,
  type Incident,
  type IncidentListState,
  type IncidentSeverity,
  type IncidentState,
} from "./incident-preview"

/**
 * Presentation model for the Incidents index (board 41).
 *
 * Board 41 has a real defect: its row grid declares six columns
 * (`dot | Incident | Severity | Affected | Owner | Opened`) but each row renders
 * only five cells, running Affected and Owner together. The view this module
 * feeds renders six header cells and six body cells, one per declared column —
 * the defect is not reproduced (plan §4).
 *
 * Severity is shown in the fixture's own vocabulary (`SEV-1`…`SEV-4`) with a
 * band word ("major" / "minor" / "info") beside it. The band is a label, never a
 * substitute for the recorded severity.
 */

export type IncidentSeverityBand = "major" | "minor" | "info"

export const INCIDENT_BAND_LABELS: Record<IncidentSeverityBand, string> = {
  major: "major",
  minor: "minor",
  info: "info",
}

export function incidentSeverityBand(severity: IncidentSeverity): IncidentSeverityBand {
  if (severity === "SEV-1" || severity === "SEV-2") return "major"
  if (severity === "SEV-3") return "minor"
  return "info"
}

export function incidentSeverityTone(severity: IncidentSeverity): "crit" | "warn" | "neutral" {
  const band = incidentSeverityBand(severity)
  if (band === "major") return "crit"
  if (band === "minor") return "warn"
  return "neutral"
}

export function incidentStateTone(state: IncidentState): "ok" | "warn" | "crit" | "neutral" {
  if (state === "resolved") return "ok"
  if (state === "investigating") return "crit"
  if (state === "identified" || state === "mitigating") return "warn"
  return "neutral"
}

/** The surfaces an incident names. The fixture records one service plus its env. */
export function incidentAffected(incident: Incident): string[] {
  return [incident.service, incident.env]
}

/** Open incidents first, then the board's severity order. */
export function incidentRows(state: IncidentListState): Incident[] {
  return incidentFixtures
    .filter((incident) => incidentMatches(incident, state))
    .sort((left, right) => {
      const open = Number(isOpenIncident(right)) - Number(isOpenIncident(left))
      if (open !== 0) return open
      return INCIDENT_SEVERITY_ORDER[left.severity] - INCIDENT_SEVERITY_ORDER[right.severity]
    })
}

/**
 * The state after the reader empties the query bar.
 *
 * The bar emits `empty` rather than an empty `submit`, so a page that handled only
 * `submit` kept the saved search after its text was deleted.
 */
export function clearedIncidentQuery(state: IncidentListState): IncidentListState {
  return { ...state, search: "" }
}

export type IncidentTimelineRow = {
  at: string
  /** Board 41's short clock, e.g. "11:12". */
  clock: string
  /** The absolute stamp, for the accessible name. */
  stamp: string
  action: string
  actor: string
  detail: string | null
}

export function incidentTimeline(incident: Incident | null): IncidentTimelineRow[] {
  if (!incident) return []
  return [...incident.timeline]
    .sort((left, right) => Date.parse(left.at) - Date.parse(right.at))
    .map((event) => ({
      at: event.at,
      clock: formatGovernClock(event.at).slice(0, 5),
      stamp: formatGovernStamp(event.at),
      action: event.action,
      actor: event.actor,
      detail: event.detail,
    }))
}

export type IncidentWindow = {
  started: string
  detected: string
  resolved: string | null
  acknowledged: string | null
  mitigated: string | null
}

export function incidentWindow(incident: Incident): IncidentWindow {
  return {
    started: incident.startedAt,
    detected: incident.detectedAt,
    resolved: incident.resolvedAt,
    acknowledged: incident.acknowledgedAt,
    mitigated: incident.mitigatedAt,
  }
}

/** Board 41 shows "11:12" for today and "Nov 21" for an older row. */
export function incidentOpenedLabel(incident: Incident, now: number = GOVERN_NOW): string {
  const started = Date.parse(incident.startedAt)
  if (!Number.isFinite(started)) return "—"
  const age = now - started
  if (age < 24 * 3_600_000) return formatGovernClock(incident.startedAt)
  return formatGovernShortDate(incident.startedAt)
}

export type IncidentFacetValue = {
  value: string
  label: string
  count: number
  selected?: boolean
}

export type IncidentFacet = {
  field: string
  label: string
  values: IncidentFacetValue[]
  bars?: boolean
}

/** Facets are URL-backed: the incident codec parses these three lists. */
export function incidentFacets(state: IncidentListState): IncidentFacet[] {
  const rows = incidentFixtures
  const stateValues = INCIDENT_STATES.map((entry) => ({
    value: entry,
    label: INCIDENT_STATE_LABELS[entry],
    count: rows.filter((incident) => incidentMatches(incident, { ...state, states: [] }) && incident.state === entry).length,
    selected: state.states.includes(entry),
  })).filter((entry) => entry.count > 0 || entry.selected)

  const severityValues = INCIDENT_SEVERITIES.map((entry) => ({
    value: entry,
    label: `${entry} · ${INCIDENT_BAND_LABELS[incidentSeverityBand(entry)]}`,
    count: rows.filter((incident) => incidentMatches(incident, { ...state, severities: [] }) && incident.severity === entry)
      .length,
    selected: state.severities.includes(entry),
  })).filter((entry) => entry.count > 0 || entry.selected)

  const ownerValues = incidentOwners()
    .map((owner) => ({
      value: owner,
      label: owner,
      count: rows.filter((incident) => incidentMatches(incident, { ...state, owners: [] }) && (incident.owner ?? "Unassigned") === owner)
        .length,
      selected: state.owners.includes(owner),
    }))
    .filter((entry) => entry.count > 0 || entry.selected)

  return [
    { field: "state", label: "State", values: stateValues, bars: true },
    { field: "severity", label: "Severity", values: severityValues, bars: true },
    { field: "owner", label: "Owner", values: ownerValues, bars: true },
  ]
}

export type IncidentStats = {
  open: number
  unacknowledged: number
  major: number
  resolved: number
  affectedSurfaces: number
}

export function incidentStats(rows: Incident[]): IncidentStats {
  const surfaces = new Set<string>()
  for (const row of rows) if (isOpenIncident(row)) surfaces.add(row.service)
  return {
    open: rows.filter(isOpenIncident).length,
    unacknowledged: rows.filter((row) => isOpenIncident(row) && !row.acknowledgedAt).length,
    major: rows.filter((row) => isOpenIncident(row) && incidentSeverityBand(row.severity) === "major").length,
    resolved: rows.filter((row) => row.state === "resolved").length,
    affectedSurfaces: surfaces.size,
  }
}
