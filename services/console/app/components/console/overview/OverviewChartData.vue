<script setup lang="ts">
import { computed } from "vue"
import { formatDuration } from "@/lib/format"
import { formatGovernNumber } from "@/lib/govern-format"
import type { LatencySeries } from "@/lib/latency-series"
import {
  overviewChartBucketLabel,
  overviewChartRows,
  type OverviewLatencyChartRow,
  type OverviewRunChartRow,
} from "@/lib/overview-view"
import type { RunSeries } from "@/lib/run-series"

/**
 * The chart data disclosure under the Overview charts.
 *
 * Both tables are views of the two live `operator.timeseries.read.v1` reads
 * already on the page — no second fetch and no fixture. A disclosure starts
 * closed, keeps every row the series returned, and names the bucket width the
 * response reported rather than assuming 15 minutes. A pre-retention bucket is
 * shown as a gap with dashes, never as zero runs; a missed series says it was not
 * read.
 */
const props = defineProps<{
  runSeries: RunSeries | null
  latencySeries: LatencySeries | null
  runPending?: boolean
  runReason?: string | null
  latencyPending?: boolean
  latencyReason?: string | null
}>()

const runRows = computed(() => overviewChartRows(props.runSeries))
const latencyRows = computed(() => overviewChartRows(props.latencySeries))

function runState(): string {
  if (props.runSeries) return ""
  if (props.runPending) return "Reading the runs and errors series…"
  if (props.runReason) return `Could not read the runs and errors series. ${props.runReason}`
  return "The runs and errors series was not read."
}

function latencyState(): string {
  if (props.latencySeries) return ""
  if (props.latencyPending) return "Reading the latency series…"
  if (props.latencyReason) return `Could not read the latency series. ${props.latencyReason}`
  return "The latency series was not read."
}

function stateLabel(status: OverviewRunChartRow["status"] | OverviewLatencyChartRow["status"]): string {
  if (status === "gap") return "gap"
  if (status === "still-open") return "still open"
  if (status === "partial") return "partial"
  return "complete"
}

function countLabel(value: number | null): string {
  return value === null ? "—" : formatGovernNumber(value)
}

function durationLabel(value: number | null): string {
  return value === null ? "—" : formatDuration(value)
}
</script>

<template>
  <details class="chart-data" data-chart-data>
    <summary class="chart-data-summary">Chart data</summary>
    <div class="flex min-w-0 flex-col gap-4 border-t border-line-subtle px-4 py-3">
      <section class="flex min-w-0 flex-col gap-2">
        <h3 class="text-xs font-medium text-fg-1">
          Runs and errors
          <span v-if="runSeries" class="font-mono font-normal text-fg-3">{{ overviewChartBucketLabel(runSeries) }}</span>
        </h3>
        <div v-if="!runSeries" class="text-xs leading-5 text-fg-3" data-chart-data-state="runs">
          {{ runState() }}
        </div>
        <p v-else-if="runRows.length === 0" class="text-xs leading-5 text-fg-3">The runs series returned no buckets.</p>
        <div v-else class="ix-scroll min-w-0 overflow-auto">
          <table class="chart-table w-full border-separate border-spacing-0" data-chart-table="runs">
            <caption class="sr-only">Runs and errors per {{ runSeries.bucket }} bucket</caption>
            <thead>
              <tr>
                <th scope="col">Bucket</th>
                <th scope="col" data-align="right">Runs</th>
                <th scope="col" data-align="right">Errors</th>
                <th scope="col">State</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in runRows" :key="row.at">
                <td class="font-mono">{{ row.atLabel }}</td>
                <td class="font-mono tabular-nums" data-align="right">{{ countLabel(row.runs) }}</td>
                <td class="font-mono tabular-nums" data-align="right">{{ countLabel(row.errors) }}</td>
                <td class="text-fg-3">{{ stateLabel(row.status) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="flex min-w-0 flex-col gap-2">
        <h3 class="text-xs font-medium text-fg-1">
          Latency
          <span v-if="latencySeries" class="font-mono font-normal text-fg-3">{{ overviewChartBucketLabel(latencySeries) }}</span>
        </h3>
        <div v-if="!latencySeries" class="text-xs leading-5 text-fg-3" data-chart-data-state="latency">
          {{ latencyState() }}
        </div>
        <p v-else-if="latencyRows.length === 0" class="text-xs leading-5 text-fg-3">
          The latency series returned no readings in this window.
        </p>
        <div v-else class="ix-scroll min-w-0 overflow-auto">
          <table class="chart-table w-full border-separate border-spacing-0" data-chart-table="latency">
            <caption class="sr-only">p50 and p95 latency per {{ latencySeries.bucket }} bucket</caption>
            <thead>
              <tr>
                <th scope="col">Bucket</th>
                <th scope="col" data-align="right">p50</th>
                <th scope="col" data-align="right">p95</th>
                <th scope="col">State</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in latencyRows" :key="row.at">
                <td class="font-mono">{{ row.atLabel }}</td>
                <td class="font-mono tabular-nums" data-align="right">{{ durationLabel(row.p50) }}</td>
                <td class="font-mono tabular-nums" data-align="right">{{ durationLabel(row.p95) }}</td>
                <td class="text-fg-3">{{ stateLabel(row.status) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
  </details>
</template>

<style scoped>
.chart-data {
  border: 1px solid var(--ix-line);
  border-radius: 9px;
  background: var(--ix-surface);
}

.chart-data-summary {
  cursor: pointer;
  padding: 0.625rem 1rem;
  font-size: 0.8125rem;
  font-weight: 500;
  color: var(--ix-fg-2);
}

.chart-data-summary:hover {
  color: var(--ix-fg-1);
}

.chart-data-summary:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.chart-table {
  font-size: 0.75rem;
}

.chart-table thead th {
  height: var(--ix-table-header-height);
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.75rem;
  color: var(--ix-fg-3);
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}

.chart-table tbody td {
  height: var(--ix-table-row-height);
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.75rem;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

.chart-table tbody tr:last-child td {
  border-bottom: 0;
}

.chart-table [data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
</style>
