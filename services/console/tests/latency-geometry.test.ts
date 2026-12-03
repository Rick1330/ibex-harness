import { describe, expect, it } from "vitest"

import { foldLatencySeries } from "../app/lib/latency-series"
import { bucketWidthMs, latencyGeometry } from "../app/lib/latency-geometry"
import type { OperatorTimeseries } from "../shared/operator/contracts"

const FROM = "2026-10-30T11:00:00Z"
const TO = "2026-10-30T19:00:00Z"

type Reading = { at: string; p50: number; p95: number }

function latencyWindow(readings: Reading[]): OperatorTimeseries {
  return {
    schema_version: "operator.timeseries.read.v1",
    metric: "latency",
    bucket: "15m",
    sampled: false,
    sample_reason: null,
    from: FROM,
    to: TO,
    observed_at: TO,
    series: [
      {
        key: "latency_p50",
        label: "p50",
        unit: "ms",
        bucket: "15m",
        covers_from: null,
        points: readings.map(({ at, p50 }) => ({ at, value: p50, n: 2, complete: true })),
      },
      {
        key: "latency_p95",
        label: "p95",
        unit: "ms",
        bucket: "15m",
        covers_from: null,
        points: readings.map(({ at, p95 }) => ({ at, value: p95, n: 2, complete: true })),
      },
    ],
  }
}

describe("latency chart geometry", () => {
  it("puts each surviving reading at its elapsed time and breaks the line across a missing bucket", () => {
    // 12:00, 12:15 and 18:00: the API omitted every bucket between them.
    const series = foldLatencySeries(
      latencyWindow([
        { at: "2026-10-30T12:00:00Z", p50: 400, p95: 900 },
        { at: "2026-10-30T12:15:00Z", p50: 500, p95: 1_000 },
        { at: "2026-10-30T18:00:00Z", p50: 600, p95: 2_500 },
      ]),
    )

    const geometry = latencyGeometry(series)

    expect(geometry.points.map((point) => point.fraction)).toEqual([0.125, 0.15625, 0.875])
    expect(geometry.points.map((point) => point.p95)).toEqual([900, 1_000, 2_500])
    // The first two are one bucket apart; the third is hours away. Index spacing
    // would have drawn all three at equal distance.
    expect(geometry.points[1]!.fraction - geometry.points[0]!.fraction).toBeLessThan(
      geometry.points[2]!.fraction - geometry.points[1]!.fraction,
    )
    // A missing bucket is a gap in the path, not a line crossing it.
    expect(geometry.runs.map((run) => run.length)).toEqual([2, 1])
  })

  it("spaces the axis labels by time too, and anchors the window edges", () => {
    const geometry = latencyGeometry(
      foldLatencySeries(
        latencyWindow([
          { at: "2026-10-30T12:00:00Z", p50: 400, p95: 900 },
          { at: "2026-10-30T18:00:00Z", p50: 600, p95: 2_500 },
        ]),
      ),
    )

    expect(geometry.ticks.map((tick) => tick.fraction)).toEqual([0, 0.25, 0.5, 0.75, 1])
    expect(geometry.ticks[0]?.anchor).toBe("start")
    expect(Date.parse(geometry.ticks[0]!.at)).toBe(Date.parse(FROM))
    expect(geometry.ticks[1]?.anchor).toBe("middle")
    expect(geometry.ticks[4]?.anchor).toBe("end")
    expect(Date.parse(geometry.ticks[4]!.at)).toBe(Date.parse(TO))
  })

  it("labels a single covered bucket at the marker's own position and centres it", () => {
    const geometry = latencyGeometry(
      foldLatencySeries(latencyWindow([{ at: "2026-10-30T12:00:00Z", p50: 400, p95: 900 }])),
    )

    expect(geometry.points).toHaveLength(1)
    expect(geometry.points[0]?.fraction).toBe(0.125)
    expect(geometry.ticks).toEqual([{ at: "2026-10-30T12:00:00Z", fraction: 0.125, anchor: "middle" }])
  })

  it("reads the contract's bucket widths and refuses one it does not serve", () => {
    expect(bucketWidthMs("15m")).toBe(900_000)
    expect(bucketWidthMs("1h")).toBe(3_600_000)
    expect(bucketWidthMs("6h")).toBe(21_600_000)
    expect(bucketWidthMs("1d")).toBe(86_400_000)
    expect(bucketWidthMs("7m")).toBeNull()
  })
})
