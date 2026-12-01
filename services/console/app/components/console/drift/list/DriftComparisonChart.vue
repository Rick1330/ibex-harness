<script setup lang="ts">
import { computed } from "vue"
import { formatGovernShortDate } from "@/lib/govern-format"
import {
  DRIFT_PLOT_HEIGHT,
  driftBudgetLabelTop,
  driftChartGeometry,
  formatComparisonValue,
} from "@/lib/drift-view"
import type { DriftComparison } from "@/lib/drift-preview"

/**
 * Board 42's baseline-vs-now line chart.
 *
 * The plot is a stretched SVG and the axis labels are HTML, so the numbers are
 * not distorted by the panel width. Colour is not the only signal: the legend
 * names the series, the baseline is neutral and the observation is the accent,
 * and the budget-share rule is dashed and labelled.
 *
 * The geometry is computed at the plot's own height, and the label's `top` is the
 * rule's y as a percentage of that height, so the text sits on the line it
 * explains instead of two units away from it.
 */
const props = defineProps<{ comparison: DriftComparison }>()

const geometry = computed(() => driftChartGeometry(props.comparison, { height: DRIFT_PLOT_HEIGHT }))
const last = computed(() => props.comparison.points.at(-1) ?? null)
const first = computed(() => props.comparison.points[0] ?? null)

const description = computed(() => {
  if (!first.value || !last.value) return `${props.comparison.metric}: no points in the window.`
  return `${props.comparison.metric}. Baseline ${formatComparisonValue(first.value.baseline, "tokens")} tokens, observed ${formatComparisonValue(last.value.observed, "tokens")} tokens at the end of the window.`
})

function tickLabel(value: number): string {
  return value.toLocaleString("en-US")
}

function percentFromY(y: number): string {
  return `${(y / DRIFT_PLOT_HEIGHT) * 100}%`
}

const xTicks = computed(() => {
  const points = props.comparison.points
  if (!points.length) return []
  const indexes = [0, 0.25, 0.5, 0.75, 1].map((fraction) => Math.round((points.length - 1) * fraction))
  return indexes.map((index) => formatGovernShortDate(points[index]?.at ?? ""))
})

const markerLeft = computed(() => (geometry.value.markerX === null ? null : `${(geometry.value.markerX / 1100) * 100}%`))
const budgetTop = computed(() => driftBudgetLabelTop(props.comparison))
</script>

<template>
  <figure class="flex min-w-0 flex-col gap-2">
    <figcaption class="sr-only">{{ description }}</figcaption>
    <div class="flex min-w-0 gap-2">
      <div class="relative h-[218px] w-[4.25rem] shrink-0 font-mono text-[0.71875rem] text-fg-3" aria-hidden="true">
        <span
          v-for="tick in geometry.yTicks"
          :key="tick.value"
          class="absolute right-1 -translate-y-1/2"
          :style="{ top: percentFromY(tick.y) }"
        >{{ tickLabel(tick.value) }}</span>
      </div>
      <div class="relative h-[218px] min-w-0 flex-1">
        <svg
          class="block h-full w-full"
          :viewBox="`0 0 1100 ${DRIFT_PLOT_HEIGHT}`"
          role="img"
          :aria-label="description"
          preserveAspectRatio="none"
        >
          <g aria-hidden="true">
            <line
              v-for="tick in geometry.yTicks"
              :key="`grid-${tick.value}`"
              x1="0"
              x2="1100"
              :y1="tick.y"
              :y2="tick.y"
              stroke="var(--ix-line-subtle)"
            />
            <line
              v-if="geometry.budgetY !== null"
              x1="0"
              x2="1100"
              :y1="geometry.budgetY"
              :y2="geometry.budgetY"
              stroke="var(--ix-warn)"
              stroke-dasharray="4 4"
              opacity="0.7"
            />
            <path :d="geometry.baselinePath" fill="none" stroke="var(--ix-fg-off)" stroke-width="1.6" />
            <path :d="geometry.observedPath" fill="none" stroke="var(--ix-viz-1)" stroke-width="1.6" />
            <line
              v-if="geometry.markerX !== null"
              :x1="geometry.markerX"
              :x2="geometry.markerX"
              y1="0"
              :y2="DRIFT_PLOT_HEIGHT"
              stroke="var(--ix-fg-3)"
              stroke-dasharray="3 3"
            />
          </g>
        </svg>
        <span
          v-if="budgetTop"
          class="absolute right-0 -translate-y-[135%] bg-surface px-0.5 font-mono text-[0.6875rem] whitespace-nowrap text-warn"
          :style="{ top: budgetTop }"
          aria-hidden="true"
        >budget share</span>
        <span
          v-if="markerLeft"
          class="absolute top-1 font-mono text-[0.6875rem] text-fg-3"
          :style="{ left: `calc(${markerLeft} + 5px)` }"
          aria-hidden="true"
        >{{ comparison.marker?.label }}</span>
      </div>
    </div>
    <div class="flex justify-between pr-0 pl-[4.75rem] font-mono text-[0.71875rem] text-fg-3" aria-hidden="true">
      <span v-for="(tick, index) in xTicks" :key="`${tick}-${index}`">{{ tick }}</span>
    </div>
  </figure>
</template>
