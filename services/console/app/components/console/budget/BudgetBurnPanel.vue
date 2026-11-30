<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import BoardLineChart from "@/components/console/preview/BoardLineChart.vue"
import type { BudgetBurn } from "@/lib/budget-content"
import {
  BUDGET_BURN_X_TICKS,
  BUDGET_BURN_Y_TICKS,
  budgetBurnLabel,
  budgetUsdRate,
  burnIsOverPace,
} from "@/lib/budget-detail"

/**
 * The burn-rate panel (board 43).
 *
 * The board's own chart cannot render: its "limit pace" line is computed at a
 * negative y (off the canvas) and its series falls outside the axis domain. The
 * intent is legible — hourly burn plotted against the pace the limit allows — so
 * the axis and series are kept and the threshold is placed where it belongs, on
 * the scale, near the floor. The note under the chart states what that means
 * instead of leaving a reader to infer it from a line hugging zero.
 */
const props = defineProps<{ burn: BudgetBurn }>()

const label = computed(() => budgetBurnLabel(props.burn))
const overPace = computed(() => burnIsOverPace(props.burn))
const series = computed(() => [
  { key: "burn", label: "Burn", values: props.burn.seriesUsdPerHour, tone: "viz-1" as const },
])
const threshold = computed(() => ({ value: props.burn.paceUsdPerHour, label: "limit pace" }))
</script>

<template>
  <IxPanel :title="`Burn rate, ${burn.agent}`" sub="month to date">
    <div class="flex min-w-0 flex-col gap-3">
      <BoardLineChart
        :series="series"
        :y-ticks="BUDGET_BURN_Y_TICKS"
        :x-ticks="BUDGET_BURN_X_TICKS"
        :threshold="threshold"
        :label="label"
        :height="220"
      />
      <p class="text-xs leading-5 text-fg-3">
        Dollars per hour against the pace that would spend the ceiling exactly over the window
        (<span class="font-mono text-fg-2">{{ budgetUsdRate(burn.paceUsdPerHour) }}/h</span>).
        <template v-if="overPace">Every plotted hour is above that pace.</template>
        <template v-else>Some hours are below the pace; the total still decides the state.</template>
        The series is a labelled fixture, not a billing record.
      </p>
    </div>
  </IxPanel>
</template>
