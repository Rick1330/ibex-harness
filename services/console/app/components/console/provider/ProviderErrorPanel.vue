<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import BoardLineChart from "@/components/console/preview/BoardLineChart.vue"
import type { ProviderErrorSeries } from "@/lib/provider-content"
import { PROVIDER_ERROR_Y_TICKS, PROVIDER_X_TICKS, providerErrorLabel } from "@/lib/provider-detail"

/**
 * "<model>, error rate" (board 45).
 *
 * One series and the alert threshold it is judged against. The board draws five
 * gridlines whose labels round to 3/2/1/1/0 percent — a duplicate tick — so the
 * axis here keeps the meaningful four. The threshold sits at 1.5%, between the
 * top two gridlines, where the board's dashed line is.
 */
const props = defineProps<{ series: ProviderErrorSeries }>()

const chartSeries = computed(() => [
  { key: "error", label: "error rate", values: props.series.seriesPercent, tone: "crit" as const },
])
const threshold = computed(() => ({
  value: props.series.alertThresholdPercent,
  label: "alert threshold",
}))
const label = computed(() => providerErrorLabel(props.series))
</script>

<template>
  <IxPanel :title="`${series.model}, error rate`" sub="24 h">
    <BoardLineChart
      :series="chartSeries"
      :y-ticks="PROVIDER_ERROR_Y_TICKS"
      :x-ticks="PROVIDER_X_TICKS"
      :threshold="threshold"
      :label="label"
      :height="240"
    />
  </IxPanel>
</template>
