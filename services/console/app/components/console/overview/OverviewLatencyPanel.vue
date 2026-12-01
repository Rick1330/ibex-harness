<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import OverviewLatencyChart from "./OverviewLatencyChart.vue"
import { overviewLatencySeries, type OverviewLatency } from "@/lib/overview-view"
import type { PublicOperatorTraceList } from "~~/shared/operator/public"

/**
 * "Latency" (board 11, middle panel).
 *
 * The board draws p50 and p95 as two lines on one time axis and nothing else:
 * the legend sits in the panel header, there is no histogram, no figure strip
 * and no note under the plot. The lines are the running percentiles of the
 * durations this page read (no route serves a window latency series).
 */
const props = defineProps<{ latency: OverviewLatency; traces: PublicOperatorTraceList | null }>()

const series = computed(() => overviewLatencySeries(props.traces))
</script>

<template>
  <IxPanel title="Latency" sub="p50 and p95" flush>
    <template #actions>
      <div class="flex items-center gap-4 text-xs text-fg-2">
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-viz-1" aria-hidden="true" />p50</span>
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-warn" aria-hidden="true" />p95</span>
      </div>
    </template>
    <div class="px-4 py-3.5">
      <OverviewLatencyChart :series="series" />
    </div>
  </IxPanel>
</template>
