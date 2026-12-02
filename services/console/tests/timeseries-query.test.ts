import { describe, expect, it } from "vitest"

import {
  TimeseriesQueryError,
  parseLiveTimeseriesQuery,
  serializeLiveTimeseriesQuery,
} from "../shared/operator/timeseries-query"

const FROM = "2026-11-23T12:00:00Z"
const TO = "2026-11-23T15:00:00Z"

describe("live timeseries query codec", () => {
  it("round-trips the four allowlisted fields", () => {
    const parsed = parseLiveTimeseriesQuery(
      new URLSearchParams(`metric=runs&from=${FROM}&to=${TO}&bucket=1h`),
    )
    expect(parsed).toEqual({ metric: "runs", from: FROM, to: TO, bucket: "1h" })
    const serialized = serializeLiveTimeseriesQuery(parsed)
    expect(serialized.get("metric")).toBe("runs")
    expect(serialized.get("bucket")).toBe("1h")
    expect(serialized.get("from")).toBe(FROM)
    expect(serialized.get("to")).toBe(TO)
  })

  it("keeps from and to optional so the route fills the missing bound", () => {
    const onlyFrom = parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&from=${FROM}`))
    expect(onlyFrom).toEqual({ metric: "runs", from: FROM, to: null, bucket: null })

    const onlyTo = parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&to=${TO}`))
    expect(onlyTo).toEqual({ metric: "runs", from: null, to: TO, bucket: null })

    const neither = parseLiveTimeseriesQuery(new URLSearchParams("metric=runs"))
    expect(neither).toEqual({ metric: "runs", from: null, to: null, bucket: null })
  })

  it("still rejects a present bound that is not an RFC 3339 instant", () => {
    expect(() => parseLiveTimeseriesQuery(new URLSearchParams("metric=runs&from=2026-11-23"))).toThrow(
      TimeseriesQueryError,
    )
  })

  it("keeps bucket optional so the API can choose the width", () => {
    const parsed = parseLiveTimeseriesQuery(new URLSearchParams(`metric=sessions&from=${FROM}&to=${TO}`))
    expect(parsed.bucket).toBeNull()
    expect(serializeLiveTimeseriesQuery(parsed).get("bucket")).toBeNull()
  })

  it("rejects an unknown field instead of forwarding it", () => {
    expect(() =>
      parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&from=${FROM}&to=${TO}&agent_id=x`)),
    ).toThrow(TimeseriesQueryError)
  })

  it("rejects a missing or unknown metric", () => {
    expect(() => parseLiveTimeseriesQuery(new URLSearchParams(`from=${FROM}&to=${TO}`))).toThrow(
      TimeseriesQueryError,
    )
    expect(() =>
      parseLiveTimeseriesQuery(new URLSearchParams(`metric=tokens&from=${FROM}&to=${TO}`)),
    ).toThrow(TimeseriesQueryError)
  })

  it("requires an RFC 3339 instant with an offset", () => {
    expect(() =>
      parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&from=2026-11-23&to=${TO}`)),
    ).toThrow(TimeseriesQueryError)
    // A local datetime without an offset is not an instant.
    expect(() =>
      parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&from=2026-11-23T12:00:00&to=${TO}`)),
    ).toThrow(TimeseriesQueryError)
    expect(() =>
      parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&from=${FROM}&to=${FROM}`)),
    ).toThrow(TimeseriesQueryError)
  })

  it("rejects an unknown bucket", () => {
    expect(() =>
      parseLiveTimeseriesQuery(new URLSearchParams(`metric=runs&from=${FROM}&to=${TO}&bucket=7m`)),
    ).toThrow(TimeseriesQueryError)
  })

  it("sends only the bound that exists, so the API fills the other", () => {
    const onlyFrom = serializeLiveTimeseriesQuery({ metric: "runs", from: FROM, to: null, bucket: null })
    expect(onlyFrom.get("from")).toBe(FROM)
    expect(onlyFrom.get("to")).toBeNull()

    const onlyTo = serializeLiveTimeseriesQuery({ metric: "runs", from: null, to: TO, bucket: null })
    expect(onlyTo.get("to")).toBe(TO)
    expect(onlyTo.get("from")).toBeNull()

    const neither = serializeLiveTimeseriesQuery({ metric: "runs", from: null, to: null, bucket: null })
    expect(neither.get("from")).toBeNull()
    expect(neither.get("to")).toBeNull()
  })

  it("takes the first member of a repeated framework query value", () => {
    const parsed = parseLiveTimeseriesQuery({
      metric: ["runs", "latency"],
      from: FROM,
      to: TO,
      bucket: null,
    })
    expect(parsed.metric).toBe("runs")
    expect(parsed.bucket).toBeNull()
  })
})
