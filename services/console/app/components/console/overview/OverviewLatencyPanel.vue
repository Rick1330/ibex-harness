<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import OverviewLatencyChart from "./OverviewLatencyChart.vue"
import { hasCoveredPoint, latencyEmptyState, type LatencySeries } from "@/lib/latency-series"
import { sampledLabel } from "@/lib/sampled-label"

/**
 * "Latency" (board 11, middle panel).
 *
 * The board draws p50 and p95 as two lines on one time axis and nothing else.
 * The lines are the percentiles `operator.timeseries.read.v1` reports for the
 * window (`metric=latency`), not a running percentile of the five rows this page
 * loaded. A failed read renders the panel's refusal; no fixture is substituted.
 */
const props = defineProps<{ series: LatencySeries | null; pending: boolean; reason: string | null }>()

const sampled = computed(() => sampledLabel(props.series))
const hasCoveredPoints = computed(() => hasCoveredPoint(props.series))
const emptyState = computed(() => latencyEmptyState(props.series))
</script>

<template>
  <IxPanel title="Latency" sub="p50 and p95" flush>
    <template #actions>
      <div class="flex items-center gap-4 text-xs text-fg-2">
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-viz-1" aria-hidden="true" />p50</span>
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-warn" aria-hidden="true" />p95</span>
        <span v-if="sampled" class="font-mono text-[0.6875rem] text-fg-3">{{ sampled }}</span>
      </div>
    </template>
    <div class="px-4 py-3.5">
      <OverviewLatencyChart v-if="series && hasCoveredPoints" :series="series" />
      <p v-else-if="emptyState === 'retention'" class="text-xs text-fg-3">No bucket in this window is inside retention.</p>
      <p v-else-if="emptyState === 'no-readings'" class="text-xs text-fg-3">No latency readings in this window.</p>
      <p v-else-if="pending" class="text-xs text-fg-3">Reading the latency series…</p>
      <IxVerdict v-else tone="unavailable" title="Could not read the latency series" :body="reason ?? undefined" />
    </div>
  </IxPanel>
</template>
