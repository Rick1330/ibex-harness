import type { ProposedTimeseries } from "@/lib/v2-contracts"

/**
 * Labelled fixture for the proposed timeseries contract.
 *
 * One day of hourly buckets for the Sessions board's "sessions over time" chart.
 * The last bucket is incomplete and the series is not sampled, so the chart can
 * say both things honestly. No real tenant data.
 */
export const sessionsTimeseriesFixture: ProposedTimeseries = {
  from: "2026-11-23T12:00:00Z",
  to: "2026-11-24T12:00:00Z",
  sampled: false,
  series: [
    {
      key: "runs",
      label: "Sessions",
      unit: "runs",
      bucket: "1h",
      points: [
        { at: "2026-11-23T12:00:00Z", value: 41, complete: true },
        { at: "2026-11-23T13:00:00Z", value: 38, complete: true },
        { at: "2026-11-23T14:00:00Z", value: 52, complete: true },
        { at: "2026-11-23T15:00:00Z", value: 61, complete: true },
        { at: "2026-11-23T16:00:00Z", value: 58, complete: true },
        { at: "2026-11-23T17:00:00Z", value: 44, complete: true },
        { at: "2026-11-23T18:00:00Z", value: 29, complete: true },
        { at: "2026-11-23T19:00:00Z", value: 24, complete: true },
        { at: "2026-11-23T20:00:00Z", value: 19, complete: true },
        { at: "2026-11-23T21:00:00Z", value: 22, complete: true },
        { at: "2026-11-23T22:00:00Z", value: 26, complete: true },
        { at: "2026-11-23T23:00:00Z", value: 31, complete: true },
        { at: "2026-11-24T00:00:00Z", value: 35, complete: true },
        { at: "2026-11-24T01:00:00Z", value: 33, complete: true },
        { at: "2026-11-24T02:00:00Z", value: 28, complete: true },
        { at: "2026-11-24T03:00:00Z", value: 25, complete: true },
        { at: "2026-11-24T04:00:00Z", value: 30, complete: true },
        { at: "2026-11-24T05:00:00Z", value: 39, complete: true },
        { at: "2026-11-24T06:00:00Z", value: 47, complete: true },
        { at: "2026-11-24T07:00:00Z", value: 56, complete: true },
        { at: "2026-11-24T08:00:00Z", value: 63, complete: true },
        { at: "2026-11-24T09:00:00Z", value: 71, complete: true },
        { at: "2026-11-24T10:00:00Z", value: 64, complete: true },
        { at: "2026-11-24T11:00:00Z", value: 22, complete: false },
      ],
    },
    {
      key: "errors",
      label: "Errored",
      unit: "runs",
      bucket: "1h",
      points: [
        { at: "2026-11-23T12:00:00Z", value: 0, complete: true },
        { at: "2026-11-23T13:00:00Z", value: 1, complete: true },
        { at: "2026-11-23T14:00:00Z", value: 0, complete: true },
        { at: "2026-11-23T15:00:00Z", value: 2, complete: true },
        { at: "2026-11-23T16:00:00Z", value: 1, complete: true },
        { at: "2026-11-23T17:00:00Z", value: 0, complete: true },
        { at: "2026-11-23T18:00:00Z", value: 0, complete: true },
        { at: "2026-11-23T19:00:00Z", value: 1, complete: true },
        { at: "2026-11-23T20:00:00Z", value: 0, complete: true },
        { at: "2026-11-23T21:00:00Z", value: 0, complete: true },
        { at: "2026-11-23T22:00:00Z", value: 1, complete: true },
        { at: "2026-11-23T23:00:00Z", value: 0, complete: true },
        { at: "2026-11-24T00:00:00Z", value: 1, complete: true },
        { at: "2026-11-24T01:00:00Z", value: 0, complete: true },
        { at: "2026-11-24T02:00:00Z", value: 0, complete: true },
        { at: "2026-11-24T03:00:00Z", value: 1, complete: true },
        { at: "2026-11-24T04:00:00Z", value: 0, complete: true },
        { at: "2026-11-24T05:00:00Z", value: 0, complete: true },
        { at: "2026-11-24T06:00:00Z", value: 1, complete: true },
        { at: "2026-11-24T07:00:00Z", value: 2, complete: true },
        { at: "2026-11-24T08:00:00Z", value: 1, complete: true },
        { at: "2026-11-24T09:00:00Z", value: 3, complete: true },
        { at: "2026-11-24T10:00:00Z", value: 2, complete: true },
        { at: "2026-11-24T11:00:00Z", value: 1, complete: false },
      ],
    },
  ],
}
