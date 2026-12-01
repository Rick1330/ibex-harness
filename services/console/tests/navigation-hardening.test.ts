import { describe, expect, it } from "vitest"

import { breadcrumbFor } from "../app/lib/navigation"

/**
 * Adversarial inputs for the breadcrumb.
 *
 * `breadcrumbFor` is called with the current path, which the browser supplies,
 * so the trailing-slash strip must not be steerable. The regular expression it
 * used before (`\/+$`) backtracked once per slash for a path with no trailing
 * slash, which is quadratic in a path made of slashes. At 200k characters the
 * quadratic version takes minutes and the scan below takes milliseconds, so a
 * loose 1.5 s ceiling still separates the two classes by orders of magnitude.
 */

const BOUND_MS = 1_500
const SIZE = 200_000

describe("breadcrumb adversarial path", () => {
  it("stays linear on a long run of slashes that does not end the path", () => {
    // The shape that made `\/+$` quadratic: at every start position the engine
    // swallowed the rest of the run, failed on `$`, and backtracked one slash
    // at a time. 200k slashes took tens of seconds; this scan never looks at
    // more than the tail.
    const started = performance.now()
    const crumb = breadcrumbFor(`/${"/".repeat(SIZE)}x`)
    const took = performance.now() - started

    expect(crumb).toEqual({
      group: "Workspace",
      parent: null,
      label: "Console",
      object: null,
      objectIsId: true,
      tab: null,
    })
    expect(took, `slash run then segment: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on a path of nothing but slashes", () => {
    const started = performance.now()
    const crumb = breadcrumbFor("/".repeat(SIZE))
    const took = performance.now() - started

    expect(crumb).toEqual({
      group: "Lifecycle",
      parent: null,
      label: "Overview",
      object: null,
      objectIsId: true,
      tab: null,
    })
    expect(took, `slash-only path: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on a route followed by a long run of trailing slashes", () => {
    const started = performance.now()
    const crumb = breadcrumbFor(`/sessions${"/".repeat(SIZE)}`)
    const took = performance.now() - started

    expect(crumb.label).toBe("Sessions")
    expect(crumb.object).toBeNull()
    expect(took, `trailing slashes: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("keeps the record position when slashes trail a record", () => {
    const crumb = breadcrumbFor(`/memories/m1/history${"/".repeat(1_000)}`)
    expect(crumb.label).toBe("Memories")
    expect(crumb.object).toBe("m1")
    expect(crumb.tab).toBe("History")
  })
})
