import { describe, expect, it } from "vitest"
import {
  PROVIDERS_FIXTURE,
  providerCount,
  providerReadout,
  providerRowsFor,
  readLiveProvidersSurface,
} from "../app/lib/provider-content"
import {
  PROVIDER_ERROR_Y_TICKS,
  PROVIDER_HEALTH_LABELS,
  PROVIDER_HEALTH_TONES,
  filterProviderRows,
  providerErrorLabel,
  providerRowViews,
} from "../app/lib/provider-detail"

describe("provider rows", () => {
  it("renders the board's four provider and model pairs", () => {
    const views = providerRowViews(PROVIDERS_FIXTURE.models)
    expect(views.map((view) => view.label)).toEqual([
      "openai · gpt-4.1",
      "openai · gpt-4.1-mini",
      "anthropic · claude-sonnet-5-5",
      "google · gemini-2.5-flash",
    ])
    expect(views.map((view) => view.agentsLabel)).toEqual(["3", "2", "1", "1"])
    expect(views.map((view) => view.requestsLabel)).toEqual(["4,210", "6,880", "1,490", "1,120"])
    expect(views.map((view) => view.errorLabel)).toEqual(["0.8%", "0.5%", "1.4%", "2.9%"])
    expect(views.map((view) => view.healthLabel)).toEqual(["healthy", "healthy", "healthy", "degraded"])
  })

  it("pairs every tone with a word", () => {
    expect(PROVIDER_HEALTH_LABELS.degraded).toBe("degraded")
    expect(PROVIDER_HEALTH_TONES.degraded).toBe("warn")
    expect(PROVIDER_HEALTH_TONES.healthy).toBe("ok")
    expect(PROVIDER_HEALTH_TONES.down).toBe("crit")
  })

  it("counts distinct providers, not model rows", () => {
    expect(PROVIDERS_FIXTURE.models).toHaveLength(4)
    expect(providerCount(PROVIDERS_FIXTURE)).toBe(3)
    expect(providerRowsFor(PROVIDERS_FIXTURE, "openai")).toHaveLength(2)
  })
})

describe("provider filtering", () => {
  it("narrows by text over the provider, model and role line", () => {
    expect(filterProviderRows(PROVIDERS_FIXTURE.models, { q: "gemini", healths: [] })).toHaveLength(1)
    expect(filterProviderRows(PROVIDERS_FIXTURE.models, { q: "billing", healths: [] })).toHaveLength(1)
    expect(filterProviderRows(PROVIDERS_FIXTURE.models, { q: "openai", healths: [] })).toHaveLength(2)
    expect(filterProviderRows(PROVIDERS_FIXTURE.models, { q: "", healths: [] })).toHaveLength(4)
  })

  it("applies the health filter to whole rows", () => {
    expect(filterProviderRows(PROVIDERS_FIXTURE.models, { q: "", healths: ["degraded"] })).toHaveLength(1)
    expect(filterProviderRows(PROVIDERS_FIXTURE.models, { q: "", healths: ["down"] })).toHaveLength(0)
  })
})

describe("provider readout", () => {
  it("reports credential presence and scope, never material", () => {
    const readout = providerReadout(PROVIDERS_FIXTURE, "openai")
    expect(readout?.credential).toBe("present")
    expect(readout?.credentialScope).toBe("inference")
    const serialised = JSON.stringify(PROVIDERS_FIXTURE.readouts)
    expect(serialised).not.toContain("sk-")
    expect(serialised).not.toContain("Bearer ")
  })

  it("separates throttling from health", () => {
    const google = providerReadout(PROVIDERS_FIXTURE, "google")
    expect(google?.rateLimitState).toBe("throttled")
    expect(PROVIDERS_FIXTURE.models.find((row) => row.providerId === "google")?.health).toBe("degraded")
    expect(google?.credential).toBe("present")
  })

  it("returns null for an unknown provider instead of a blank readout", () => {
    expect(providerReadout(PROVIDERS_FIXTURE, "mistral")).toBeNull()
  })
})

describe("provider error chart", () => {
  it("keeps the series inside its axis and describes the threshold", () => {
    const series = PROVIDERS_FIXTURE.errorSeries
    expect(series.seriesPercent).toHaveLength(24)
    const top = PROVIDER_ERROR_Y_TICKS[0]!.value
    expect(Math.max(...series.seriesPercent)).toBeLessThanOrEqual(top)
    expect(series.alertThresholdPercent).toBeLessThan(top)
    expect(providerErrorLabel(series)).toContain("alert threshold of 1.5 percent")
  })
})

describe("provider live read", () => {
  it("fails closed because no route is served", async () => {
    await expect(readLiveProvidersSurface()).rejects.toThrow(/design-only/)
  })
})
