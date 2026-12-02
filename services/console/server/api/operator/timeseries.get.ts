import { OperatorTimeseriesSchema } from "~~/shared/operator/contracts"
import {
  TimeseriesQueryError,
  parseLiveTimeseriesQuery,
  serializeLiveTimeseriesQuery,
} from "~~/shared/operator/timeseries-query"
import { noStore, fetchOperatorJson, toHttpError } from "~~/server/utils/operator/http"

export default defineEventHandler(async (event) => {
  noStore(event)
  try {
    const query = parseLiveTimeseriesQuery(getQuery(event))
    return await fetchOperatorJson(
      event,
      "timeseries",
      (value) => OperatorTimeseriesSchema.parse(value),
      { query: serializeLiveTimeseriesQuery(query) },
    )
  } catch (error) {
    if (error instanceof TimeseriesQueryError) {
      throw createError({
        statusCode: 400,
        statusMessage: error.message,
        data: { error: { code: "INVALID_QUERY", message: error.message } },
      })
    }
    toHttpError(error)
  }
})
