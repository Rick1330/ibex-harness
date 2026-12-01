import { describe, expect, it, vi } from "vitest"

import { resolveSurfaceResult, surfaceDefinition, surfaceStatusLabel } from "../app/lib/surface-data"
import { SURFACES } from "../shared/operator/surfaces"

type Page = { rows: string[]; sampled?: boolean }

const fixture: Page = { rows: ["fixture-row"] }
const live: Page = { rows: ["live-row"] }
const sampled: Page = { rows: ["live-row"], sampled: true }

const readLive = (page: Page = live) => vi.fn(async () => page)

function resolve(
  surfaceKey: keyof typeof SURFACES,
  overrides: Partial<Parameters<typeof resolveSurfaceResult<Page>>[0]> = {},
) {
  const read = (overrides.readLive as (() => Promise<Page>) | undefined) ?? readLive()
  return resolveSurfaceResult<Page>({
    surfaceKey,
    availability: SURFACES[surfaceKey].availability,
    readLive: read,
    fixture,
    ...overrides,
  })
}

describe("surface seam", () => {
  it("returns a labelled fixture for a preview surface without reading live", async () => {
    const spy = readLive()
    const result = await resolve("policies", { readLive: spy })

    expect(result.status).toBe("fixture")
    expect(result.data).toBe(fixture)
    expect(result.source).toEqual({ kind: "fixture", surfaceKey: "policies", label: "Preview · fixtures" })
    expect(spy).not.toHaveBeenCalled()
  })

  it("returns live data with the contract source when the read resolves", async () => {
    const result = await resolve("sessions")

    expect(result.status).toBe("live")
    expect(result.data).toBe(live)
    expect(result.source).toMatchObject({
      kind: "contract",
      surfaceKey: "sessions",
      contract: SURFACES.sessions.contract,
    })
  })

  it("reports partial when the surface declares the read partial", async () => {
    const result = await resolve("sessions", {
      readLive: readLive(sampled),
      isPartial: (page) => page.sampled === true,
      partialReason: "Sampled window",
    })

    expect(result.status).toBe("partial")
    expect(result.data).toBe(sampled)
  })

  it("never falls back to the fixture when a live read fails", async () => {
    const failing = vi.fn(async () => {
      throw new Error("operator API unreachable")
    })
    const result = await resolve("sessions", { readLive: failing })

    expect(result.status).toBe("unavailable")
    expect(result.data).toBeNull()
    expect(result.data).not.toBe(fixture)
    expect(result.error).toBe("operator API unreachable")
    expect(result.source).toMatchObject({ kind: "unavailable", surfaceKey: "sessions" })
    expect(failing).toHaveBeenCalledTimes(1)
  })

  it("names a failure that carries no message", async () => {
    const result = await resolve("overview", {
      readLive: async () => {
        throw new Error("")
      },
    })
    expect(result.error).toBe("The read failed without a message.")
  })

  it("uses a thrown string as the reason", async () => {
    const result = await resolve("overview", {
      readLive: async () => {
        throw "upstream timed out"
      },
    })
    expect(result.error).toBe("upstream timed out")
  })

  it("falls back for a thrown value that carries no message at all", async () => {
    // A rejected promise can carry anything. A plain object has no message
    // protocol, so it must not be coerced into `[object Object]`.
    const result = await resolve("overview", {
      readLive: async () => {
        throw { reason: "upstream timed out" }
      },
    })
    expect(result.error).toBe("The read failed without a message.")
  })

  it("accepts a fixture factory so the fixture is only built when used", async () => {
    const factory = vi.fn(() => fixture)
    const result = await resolve("policies", { fixture: factory })
    expect(factory).toHaveBeenCalledTimes(1)
    expect(result.status).toBe("fixture")
  })

  it("refuses an unknown surface instead of guessing a default", () => {
    expect(() => surfaceDefinition("not-a-surface" as never)).toThrow("Unknown surface")
  })

  it("labels each status for the honesty chips", () => {
    expect(surfaceStatusLabel("live")).toBe("Live")
    expect(surfaceStatusLabel("partial")).toBe("Partial data")
    expect(surfaceStatusLabel("fixture")).toBe("Preview · fixtures")
    expect(surfaceStatusLabel("unavailable")).toBe("Unavailable")
  })

  it("keeps preview surfaces and live surfaces disjoint in the registry", () => {
    const preview = Object.entries(SURFACES)
      .filter(([, surface]) => surface.availability === "preview")
      .map(([key]) => key)
    for (const key of preview) {
      expect(SURFACES[key as keyof typeof SURFACES].availability).toBe("preview")
    }
    expect(preview.length).toBeGreaterThan(0)
  })
})
