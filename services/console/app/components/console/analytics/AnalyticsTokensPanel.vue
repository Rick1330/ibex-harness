<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import BoardLineChart from "@/components/console/preview/BoardLineChart.vue"
import type { AnalyticsHourPoint } from "@/lib/analytics-content"
import { ANALYTICS_TOKEN_Y_TICKS, ANALYTICS_X_TICKS, tokenSeries, tokensChartLabel } from "@/lib/analytics-detail"

/**
 * "Tokens over time" (board 44).
 *
 * The board plots input and output for the last 24 hours with one colour per
 * series and a dot legend in the panel header. The legend is text, so the colours
 * are not the only signal, and the plot carries the same information as one
 * sentence for a screen reader.
 */
const props = defineProps<{ hours: AnalyticsHourPoint[] }>()

const series = computed(() => tokenSeries(props.hours))
const label = computed(() => tokensChartLabel(props.hours))
</script>

<template>
  <IxPanel title="Tokens over time" sub="by agent · last 24 h">
    <template #actions>
      <span class="flex items-center gap-4 text-xs text-fg-2">
        <span class="inline-flex items-center gap-1.5">
          <span class="size-2 rounded-full" :style="{ background: 'var(--ix-viz-1)' }" aria-hidden="true" />
          input
        </span>
        <span class="inline-flex items-center gap-1.5">
          <span class="size-2 rounded-full" :style="{ background: 'var(--ix-viz-2)' }" aria-hidden="true" />
          output
        </span>
      </span>
    </template>
    <BoardLineChart
      :series="series"
      :y-ticks="ANALYTICS_TOKEN_Y_TICKS"
      :x-ticks="ANALYTICS_X_TICKS"
      :label="label"
      :height="220"
    />
  </IxPanel>
</template>
