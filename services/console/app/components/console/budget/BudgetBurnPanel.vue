<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import BoardLineChart from "@/components/console/preview/BoardLineChart.vue"
import type { BudgetBurn } from "@/lib/budget-content"
import { BUDGET_BURN_X_TICKS, BUDGET_BURN_Y_TICKS, budgetBurnLabel } from "@/lib/budget-detail"

/**
 * The burn-rate panel (board 43): one line, the board's axis, the dashed limit
 * pace and no note under the plot.
 *
 * Board 43 plots its pace line off the canvas; the axis and series are kept and
 * the threshold is placed where it belongs on the scale (conformance record).
 */
const props = defineProps<{ burn: BudgetBurn }>()

const label = computed(() => budgetBurnLabel(props.burn))
const series = computed(() => [
  { key: "burn", label: "Burn", values: props.burn.seriesUsdPerHour, tone: "viz-1" as const },
])
const threshold = computed(() => ({ value: props.burn.paceUsdPerHour, label: "limit pace" }))
</script>

<template>
  <IxPanel :title="`Burn rate, ${burn.agent}`" sub="month to date">
    <BoardLineChart
      :series="series"
      :y-ticks="BUDGET_BURN_Y_TICKS"
      :x-ticks="BUDGET_BURN_X_TICKS"
      :threshold="threshold"
      :label="label"
      :height="260"
    />
  </IxPanel>
</template>
