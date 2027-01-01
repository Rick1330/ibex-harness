// @vitest-environment jsdom
import { describe, expect, it } from "vitest"
import {
  focusInsideRunList,
  nextTriageRunId,
  runIdFromClickTarget,
  triageKeyIntent,
} from "../app/lib/explore-trace-triage"

describe("explore trace triage helpers", () => {
  const rows = [{ id: "run-1" }, { id: "run-2" }, { id: "run-3" }]

  it("selects the first/last row from no selection and wraps at both ends", () => {
    expect(nextTriageRunId(rows, null, 1)).toBe("run-1")
    expect(nextTriageRunId(rows, null, -1)).toBe("run-3")
    expect(nextTriageRunId(rows, "run-3", 1)).toBe("run-1")
    expect(nextTriageRunId(rows, "run-1", -1)).toBe("run-3")
    expect(nextTriageRunId(rows, "run-1", 1)).toBe("run-2")
    expect(nextTriageRunId(rows, "run-2", -1)).toBe("run-1")
    expect(nextTriageRunId([], null, 1)).toBeNull()
  })

  it("knows whether focus is owned by the shared list root", () => {
    const root = document.createElement("div")
    root.className = "ix-list-root"
    const row = document.createElement("div")
    root.appendChild(row)
    const outside = document.createElement("button")
    expect(focusInsideRunList(row)).toBe(true)
    expect(focusInsideRunList(root)).toBe(true)
    expect(focusInsideRunList(outside)).toBe(false)
    expect(focusInsideRunList(null)).toBe(false)
  })

  it("accepts HTMLElement and SVG click targets inside a row", () => {
    const row = document.createElement("div")
    row.setAttribute("data-key", "run-2")
    const span = document.createElement("span")
    row.appendChild(span)
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg")
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path")
    svg.appendChild(path)
    row.appendChild(svg)
    expect(runIdFromClickTarget(span)).toBe("run-2")
    expect(runIdFromClickTarget(svg)).toBe("run-2")
    expect(runIdFromClickTarget(path)).toBe("run-2")
    expect(runIdFromClickTarget(document.createElement("div"))).toBeNull()
    expect(runIdFromClickTarget(null)).toBeNull()
    expect(runIdFromClickTarget(window as unknown as EventTarget)).toBeNull()
  })

  it("ignores clicks on nested interactive controls", () => {
    const row = document.createElement("div")
    row.setAttribute("data-key", "run-1")
    for (const tag of ["a", "button", "input", "select", "textarea"]) {
      const control = document.createElement(tag)
      const inner = document.createElement("span")
      control.appendChild(inner)
      row.appendChild(control)
      expect(runIdFromClickTarget(control), tag).toBeNull()
      expect(runIdFromClickTarget(inner), `${tag} child`).toBeNull()
    }
  })

  it("maps unmodified j/J/k/K/Enter to triage intents and ignores chords", () => {
    const key = (value: string, init: Partial<KeyboardEvent> = {}) =>
      triageKeyIntent({ key: value, ctrlKey: false, metaKey: false, altKey: false, ...init })
    expect(key("j")).toBe("next")
    expect(key("J")).toBe("next")
    expect(key("k")).toBe("previous")
    expect(key("K")).toBe("previous")
    expect(key("Enter")).toBe("open")
    expect(key("x")).toBeNull()
    for (const modifier of ["ctrlKey", "metaKey", "altKey"] as const) {
      expect(key("j", { [modifier]: true }), modifier).toBeNull()
      expect(key("K", { [modifier]: true }), modifier).toBeNull()
      expect(key("Enter", { [modifier]: true }), modifier).toBeNull()
    }
  })
})
