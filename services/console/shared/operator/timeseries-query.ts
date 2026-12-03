/**
 * Shared live timeseries query codec for operator.timeseries.read.v1.
 *
 * The route accepts exactly four fields. Anything else is rejected here rather
 * than forwarded: an unknown key is a caller bug, not a filter the API can
 * ignore, and a silently dropped parameter would make the read lie about the
 * window it served.
 *
 * Keep this aligned with the frozen route contract: `metric` is required,
 * `from`/`to` are optional RFC 3339 instants with an offset, and `bucket` is
 * optional so the API picks the width its retention can serve. The route fills
 * a missing `to` with now and a missing `from` with `to - 24h`, so a caller may
 * send only the bound the reader set instead of substituting the other one.
 */

import type { TimeseriesBucket, TimeseriesMetric } from "./contracts"

export type LiveTimeseriesQuery = {
  metric: TimeseriesMetric
  from: string | null
  to: string | null
  bucket: TimeseriesBucket | null
}

type QueryParams = URLSearchParams | Record<string, unknown>

const METRICS = new Set<TimeseriesMetric>(["runs", "latency", "sessions"])
const BUCKETS = new Set<TimeseriesBucket>(["15m", "1h", "6h", "1d"])

const ALLOWED = new Set(["metric", "from", "to", "bucket"])

/** RFC 3339 with a mandatory offset (`Z` or `±hh:mm`). */
const RFC3339 = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/

/** An instant is bounded well below a URL's practical limit. */
const INSTANT_MAX = 64

export class TimeseriesQueryError extends Error {
  constructor(message: string) {
    super(message)
    this.name = "TimeseriesQueryError"
  }
}

function paramGet(params: QueryParams, key: string): string | null {
  if (params instanceof URLSearchParams) return params.get(key)
  const raw = params[key]
  if (Array.isArray(raw)) return typeof raw[0] === "string" ? raw[0] : null
  return typeof raw === "string" ? raw : null
}

function assertAllowedKeys(params: QueryParams): void {
  const keys = params instanceof URLSearchParams ? params.keys() : Object.keys(params)
  for (const key of keys) {
    if (!ALLOWED.has(key)) throw new TimeseriesQueryError(`Unknown query field: ${key}`)
  }
}

function requiredString(params: QueryParams, key: string): string {
  const raw = paramGet(params, key)
  if (raw == null || raw === "") throw new TimeseriesQueryError(`${key} is required`)
  return raw
}

function parseMetric(raw: string): TimeseriesMetric {
  if (!(METRICS as Set<string>).has(raw)) {
    throw new TimeseriesQueryError("metric must be runs, latency or sessions")
  }
  return raw as TimeseriesMetric
}

function parseInstant(raw: string, key: string): string {
  if (raw.length > INSTANT_MAX) throw new TimeseriesQueryError(`${key} exceeds maximum length`)
  if (!RFC3339.test(raw) || !Number.isFinite(Date.parse(raw))) {
    throw new TimeseriesQueryError(`${key} must be an RFC 3339 instant with an offset`)
  }
  return raw
}

function optionalInstant(params: QueryParams, key: string): string | null {
  const raw = paramGet(params, key)
  if (raw == null || raw === "") return null
  return parseInstant(raw, key)
}

function parseBucket(raw: string | null): TimeseriesBucket | null {
  if (raw == null || raw === "") return null
  if (!(BUCKETS as Set<string>).has(raw)) {
    throw new TimeseriesQueryError("bucket must be 15m, 1h, 6h or 1d")
  }
  return raw as TimeseriesBucket
}

export function parseLiveTimeseriesQuery(params: QueryParams): LiveTimeseriesQuery {
  assertAllowedKeys(params)

  const metric = parseMetric(requiredString(params, "metric"))
  const from = optionalInstant(params, "from")
  const to = optionalInstant(params, "to")
  if (from !== null && to !== null && Date.parse(from) >= Date.parse(to)) {
    throw new TimeseriesQueryError("from must be before to")
  }

  return { metric, from, to, bucket: parseBucket(paramGet(params, "bucket")) }
}

export function serializeLiveTimeseriesQuery(query: LiveTimeseriesQuery): URLSearchParams {
  const params = new URLSearchParams()
  params.set("metric", query.metric)
  if (query.from !== null) params.set("from", query.from)
  if (query.to !== null) params.set("to", query.to)
  if (query.bucket) params.set("bucket", query.bucket)
  return params
}
