<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import BoardLineChart from "@/components/console/preview/BoardLineChart.vue"
import type { AnalyticsHourPoint } from "@/lib/analytics-content"
import {
  ANALYTICS_LATENCY_Y_TICKS,
  ANALYTICS_X_TICKS,
  latencyChartLabel,
  latencySeries,
} from "@/lib/analytics-detail"

/**
 * "Latency over time" (board 44).
 *
 * Two percentiles of the same proxy path over the last 24 hours. The panel's
 * `sub` says so, because the KPI row above covers the selected range and the two
 * windows must not be read as one.
 */
const props = defineProps<{ hours: AnalyticsHourPoint[] }>()

const series = computed(() => latencySeries(props.hours))
const label = computed(() => latencyChartLabel(props.hours))
</script>

<template>
  <IxPanel title="Latency over time" sub="last 24 h">
    <template #actions>
      <span class="flex items-center gap-4 text-xs text-fg-2">
        <span class="inline-flex items-center gap-1.5">
          <span class="size-2 rounded-full" :style="{ background: 'var(--ix-viz-1)' }" aria-hidden="true" />
          p50
        </span>
        <span class="inline-flex items-center gap-1.5">
          <span class="size-2 rounded-full" :style="{ background: 'var(--ix-viz-3)' }" aria-hidden="true" />
          p95
        </span>
      </span>
    </template>
    <BoardLineChart
      :series="series"
      :y-ticks="ANALYTICS_LATENCY_Y_TICKS"
      :x-ticks="ANALYTICS_X_TICKS"
      :label="label"
      :height="220"
    />
  </IxPanel>
</template>
