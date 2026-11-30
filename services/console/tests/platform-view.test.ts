import { describe, expect, it } from "vitest"

import {
  PLATFORM_CONTRACT,
  PLATFORM_GAPS,
  PLATFORM_TREND_SOURCE,
  platformDependencyRows,
  platformFreshness,
  platformQueueItems,
  platformRecoveryItems,
  platformSignals,
  platformStaleness,
  platformTrends,
  platformVerdict,
} from "../app/lib/platform-view"
import type { PublicPlatformHealth } from "../shared/operator/public"

const NOW = Date.parse("2026-11-02T09:00:30Z")

function health(overrides: Partial<PublicPlatformHealth> = {}): PublicPlatformHealth {
  return {
    dependency_health: { postgres: "ok", redis: "degraded" },
    last_backup_at: "2026-11-02T03:00:00Z",
    last_restore_drill: null,
    retention_horizon_days: 30,
    ingestion_lag_seconds: 8.8,
    dlq_depth: 0,
    degraded_mode: false,
    outbox_max_aggregate_seq: 48_213,
    deploy_image_digest: "sha256:2c81c81e9f2a4c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d",
    observed_at: "2026-11-02T09:00:00Z",
    ...overrides,
  }
}

function staleness(snapshot: PublicPlatformHealth | null) {
  return platformStaleness(snapshot?.observed_at ?? null, NOW)
}

describe("platform verdict", () => {
  it("keeps the degraded sentence the live suite asserts", () => {
    const verdict = platformVerdict({
      health: health(),
      readiness: "degraded",
      staleness: staleness(health()),
      failureDetail: null,
    })
    expect(verdict.text).toBe("1 of 2 dependencies are not reporting ok.")
  })

  it("reads a failed snapshot as unavailable and never as healthy", () => {
    const verdict = platformVerdict({
      health: null,
      readiness: "unavailable",
      staleness: staleness(null),
      failureDetail: "The read failed.",
    })
    expect(verdict.text).toBe("Platform snapshot unavailable.")
    expect(verdict.tone).toBe("warning")
  })

  it("distinguishes a refusal from a data gap", () => {
    const verdict = platformVerdict({
      health: null,
      readiness: "auth",
      staleness: staleness(null),
      failureDetail: null,
    })
    expect(verdict.text).toBe("Sign in to read platform health.")
  })

  it("does not call an empty report healthy", () => {
    const verdict = platformVerdict({
      health: health({ dependency_health: {} }),
      readiness: "no-checks",
      staleness: staleness(health({ dependency_health: {} })),
      failureDetail: null,
    })
    expect(verdict.text).toBe("The snapshot resolved but reported no dependency checks.")
    expect(verdict.caveat).toBe("An empty report is not a healthy report")
  })
})

describe("platform signals", () => {
  it("renders a zero only when the contract returned zero", () => {
    const returned = platformSignals({ health: health({ dlq_depth: 0 }), staleness: staleness(health()) })
    expect(returned.find((signal) => signal.id === "dlq-depth")?.value).toBe("0")
    expect(returned.find((signal) => signal.id === "dlq-depth")?.helper).toBe("Reported empty at observation time.")

    const missing = platformSignals({
      health: health({ dlq_depth: null }),
      staleness: staleness(health({ dlq_depth: null })),
    })
    expect(missing.find((signal) => signal.id === "dlq-depth")?.value).toBe("Not reported")
  })

  it("names the contract field and the freshness on every tile", () => {
    const signals = platformSignals({ health: health(), staleness: staleness(health()) })
    expect(signals).toHaveLength(6)
    for (const signal of signals) {
      expect(signal.field.length, signal.label).toBeGreaterThan(0)
      expect(signal.freshness, signal.label).toMatch(/^read /)
    }
    expect(signals.map((signal) => signal.field)).toContain("dependency_health")
  })

  it("marks a stale snapshot as stale in the shared freshness line", () => {
    const old = health({ observed_at: "2026-11-02T08:00:00Z" })
    const fresh = platformFreshness(old, platformStaleness(old.observed_at, NOW))
    expect(fresh).toContain("stale after 5 min")
  })

  it("says not recorded for a drill that does not exist and never invents one", () => {
    const signals = platformSignals({ health: health({ last_restore_drill: null }), staleness: staleness(health()) })
    const drill = signals.find((signal) => signal.id === "restore-drill")
    expect(drill?.value).toBe("Not recorded")
    expect(drill?.tone).toBe("warning")
  })
})

describe("platform dependencies and trends", () => {
  it("sorts findings first and keeps the platform's own status words", () => {
    const rows = platformDependencyRows(health({ dependency_health: { postgres: "ok", redis: "unavailable" } }))
    expect(rows[0]?.code).toBe("redis")
    expect(rows[0]?.statusLabel).toBe("Unavailable")
    expect(rows.map((row) => row.code)).toEqual(["redis", "postgres"])
  })

  it("renders each board trend as a named gap, not a sampled line", () => {
    const trends = platformTrends(health())
    expect(trends).toHaveLength(3)
    expect(trends[0]?.source).toBe(PLATFORM_TREND_SOURCE)
    expect(trends[0]?.sub).toBe("now 8.8 s")
    expect(trends[1]?.title).toBe("ClickHouse latency")
    expect(trends[2]?.sub).toBe("watermark 48,213")
    for (const trend of trends) expect(trend.reason.length).toBeGreaterThan(20)
  })

  it("lists every board signal the contract does not serve, once each", () => {
    const labels = PLATFORM_GAPS.map((gap) => gap.label)
    expect(labels).toContain("Check latency history")
    expect(labels).toContain("Error budget")
    expect(labels).toContain("Incident summary")
    expect(labels).toContain("Capacity and saturation")
    expect(new Set(labels).size).toBe(labels.length)
    for (const gap of PLATFORM_GAPS) {
      expect(gap.source.length, gap.label).toBeGreaterThan(0)
      expect(gap.reason.length, gap.label).toBeGreaterThan(10)
    }
  })
})

describe("platform readouts", () => {
  it("keeps queue values tied to the snapshot", () => {
    const items = platformQueueItems(health())
    expect(items.find((item) => item.label === "Dead-letter depth")?.value).toBe("0")
    expect(items.find((item) => item.label === "Serving mode")?.value).toBe("Normal")
    const missing = platformQueueItems(null)
    expect(missing.every((item) => item.value === "Not reported")).toBe(true)
  })

  it("prints the recovery facts it can and marks the rest not recorded", () => {
    const items = platformRecoveryItems(health())
    expect(items.find((item) => item.label === "Retention horizon")?.value).toBe("30 days")
    expect(items.find((item) => item.label === "Restore drill")?.value).toBe("Not recorded")
    expect(items.find((item) => item.label === "Deploy digest")?.value).toContain("sha256")
    expect(platformRecoveryItems(null).every((item) => /Not (reported|recorded)/.test(item.value))).toBe(true)
  })

  it("names the one contract the whole page reads", () => {
    expect(PLATFORM_CONTRACT).toBe("operator.platform.health.v1")
  })
})
