/**
 * Trace-shaped fixture bodies the parity stand-in serves beside the base trace
 * record. Kept out of `live-stack.mjs` so that module stays under the file
 * code-health line threshold.
 */

/**
 * A recorded tool-call run so the Tools tab renders rows instead of the
 * "unavailable"/"no calls" states; the stamps exercise the compact card layout
 * at narrow widths.
 */
export function buildTraceToolDetail(traceDetail, toolRunId, observedAt) {
  return {
    ...traceDetail,
    run_id: toolRunId,
    tools: [
      {
        tool_name: "lookup_order",
        status: "ok",
        error_code: null,
        started_at: observedAt,
        ended_at: observedAt,
      },
      {
        tool_name: "refund_quote",
        status: "error",
        error_code: "upstream_timeout",
        started_at: observedAt,
        ended_at: observedAt,
      },
    ],
    unavailable_sections: traceDetail.unavailable_sections.filter((section) => section !== "tools"),
  }
}

/**
 * Two rows with different statuses so grouping has two nonempty groups; the
 * test-only `/__test/grouped-traces` toggle swaps this list in.
 */
export function buildGroupedTraceList(traceList, traceItem) {
  return {
    ...traceList,
    items: [
      traceItem,
      {
        ...traceItem,
        trace_id: `${traceItem.trace_id}-error`,
        run_id: "11111111-1111-4111-8111-111111111119",
        request_id: `${traceItem.request_id}-error`,
        status: "error",
        error_code: "UPSTREAM_TIMEOUT",
        started_at: "2026-09-26T16:59:00Z",
        ended_at: "2026-09-26T16:59:01Z",
      },
    ],
    matched_count: 2,
    returned_count: 2,
  }
}
