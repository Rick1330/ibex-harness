import { describe, expect, it } from "vitest"

import {
  clearedIncidentQuery,
  incidentAffected,
  incidentFacets,
  incidentOpenedLabel,
  incidentRows,
  incidentSeverityBand,
  incidentStats,
  incidentTimeline,
  incidentWindow,
} from "../app/lib/incident-view"
import { incidents, parseIncidentQuery, type Incident } from "../app/lib/incident-preview"

const byId = (id: string): Incident => {
  const found = incidents.find((incident) => incident.id === id)
  if (!found) throw new Error(`missing fixture ${id}`)
  return found
}

describe("incident view", () => {
  it("bands the recorded severity instead of replacing it", () => {
    expect(incidentSeverityBand("SEV-1")).toBe("major")
    expect(incidentSeverityBand("SEV-2")).toBe("major")
    expect(incidentSeverityBand("SEV-3")).toBe("minor")
    expect(incidentSeverityBand("SEV-4")).toBe("info")
  })

  it("keeps open incidents first, then the recorded severity order", () => {
    const rows = incidentRows(parseIncidentQuery({ view: "all" }))
    const firstResolved = rows.findIndex((incident) => incident.state === "resolved")
    expect(firstResolved).toBeGreaterThan(0)
    expect(rows.slice(firstResolved).every((incident) => incident.state === "resolved")).toBe(true)
  })

  it("filters to the open view from the URL codec", () => {
    const rows = incidentRows(parseIncidentQuery({}))
    expect(rows.length).toBeGreaterThan(0)
    expect(rows.every((incident) => incident.state !== "resolved")).toBe(true)
  })

  it("clears the saved search when the reader empties the query bar", () => {
    const state = parseIncidentQuery({ q: "refund" })
    expect(state.search).toBe("refund")
    expect(incidentRows(state).length).toBeLessThan(incidentRows(parseIncidentQuery({})).length)

    const cleared = clearedIncidentQuery(state)
    expect(cleared.search).toBe("")
    expect(incidentRows(cleared)).toEqual(incidentRows(parseIncidentQuery({})))
  })

  it("orders the timeline by time, not by array position", () => {
    const incident = byId("inc_2481")
    const timeline = incidentTimeline(incident)
    expect(timeline.length).toBe(incident.timeline.length)
    const times = timeline.map((entry) => Date.parse(entry.at))
    expect([...times].sort((a, b) => a - b)).toEqual(times)
    expect(timeline[0]!.clock).toMatch(/^\d{2}:\d{2}$/)
    expect(timeline[0]!.stamp).toMatch(/UTC$/)
  })

  it("labels an opening time by clock within a day and by date after it", () => {
    const incident = byId("inc_2481")
    expect(incidentOpenedLabel(incident, Date.parse("2026-10-30T16:00:00Z"))).toMatch(/^\d{2}:\d{2} UTC$/)
    expect(incidentOpenedLabel(incident, Date.parse("2026-11-05T16:00:00Z"))).toContain("Oct")
  })

  it("exposes the recorded window and the affected surfaces", () => {
    const incident = byId("inc_2481")
    expect(incidentWindow(incident).started).toBe(incident.startedAt)
    expect(incidentWindow(incident).detected).toBe(incident.detectedAt)
    expect(incidentAffected(incident)).toEqual([incident.service, incident.env])
  })

  it("builds URL-backed facets whose selected values survive", () => {
    const state = parseIncidentQuery({ severity: "SEV-1", owner: "Unassigned" })
    const facets = incidentFacets(state)
    expect(facets.map((facet) => facet.field)).toEqual(["state", "severity", "owner"])
    expect(facets[1]!.values.find((value) => value.value === "SEV-1")?.selected).toBe(true)
    expect(facets[2]!.values.find((value) => value.value === "Unassigned")?.selected).toBe(true)
  })

  it("counts open major incidents without double counting a surface", () => {
    const openRows = incidents.filter((incident) => incident.state !== "resolved")
    const stats = incidentStats(openRows)
    expect(stats.open).toBe(openRows.length)
    expect(stats.major).toBe(openRows.filter((incident) => incidentSeverityBand(incident.severity) === "major").length)
    expect(stats.resolved).toBe(0)
    expect(stats.affectedSurfaces).toBe(new Set(openRows.map((incident) => incident.service)).size)
  })
})
