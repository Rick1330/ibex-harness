<script setup lang="ts">
import { computed } from "vue"
import { driftChartGeometry, formatComparisonValue } from "@/lib/drift-view"
import type { DriftComparison } from "@/lib/drift-preview"

/**
 * Board 42's baseline-vs-now line chart.
 *
 * Hand-rolled SVG in a fixed viewBox, scaled by the container. Colour is not the
 * only signal: the series are named in the legend and repeated in the accessible
 * description, the baseline is the neutral line and the observation is the
 * accent, and the budget-share rule is dashed and labelled.
 */
const props = defineProps<{ comparison: DriftComparison }>()

const geometry = computed(() => driftChartGeometry(props.comparison))
const last = computed(() => props.comparison.points.at(-1) ?? null)
const first = computed(() => props.comparison.points[0] ?? null)

const description = computed(() => {
  if (!first.value || !last.value) return `${props.comparison.metric}: no points in the window.`
  return `${props.comparison.metric}. Baseline ${formatComparisonValue(first.value.baseline, "tokens")} tokens, observed ${formatComparisonValue(last.value.observed, "tokens")} tokens at the end of the window.`
})

function tickLabel(value: number): string {
  return value.toLocaleString("en-US")
}
</script>

<template>
  <figure class="min-w-0">
    <figcaption class="sr-only">{{ description }}</figcaption>
    <svg
      class="block h-auto w-full"
      viewBox="0 0 1100 240"
      role="img"
      :aria-label="description"
      preserveAspectRatio="none"
    >
      <g aria-hidden="true">
        <line
          v-for="tick in geometry.yTicks"
          :key="tick.value"
          x1="58"
          x2="1092"
          :y1="tick.y"
          :y2="tick.y"
          stroke="var(--ix-line-subtle)"
        />
        <text
          v-for="tick in geometry.yTicks"
          :key="`label-${tick.value}`"
          x="52"
          :y="tick.y + 4"
          text-anchor="end"
          fill="var(--ix-fg-3)"
          font-size="11"
          font-family="var(--font-mono)"
        >
          {{ tickLabel(tick.value) }}
        </text>

        <line
          v-if="geometry.budgetY !== null"
          x1="58"
          x2="1092"
          :y1="geometry.budgetY"
          :y2="geometry.budgetY"
          stroke="var(--ix-warn)"
          stroke-dasharray="4 4"
          opacity="0.7"
        />
        <text
          v-if="geometry.budgetY !== null"
          x="1088"
          :y="geometry.budgetY - 4"
          text-anchor="end"
          fill="var(--ix-warn)"
          font-size="11"
        >
          budget share
        </text>

        <path :d="geometry.baselinePath" fill="none" stroke="var(--ix-fg-off)" stroke-width="1.6" />
        <path :d="geometry.observedPath" fill="none" stroke="var(--ix-viz-1)" stroke-width="1.6" />

        <template v-if="geometry.markerX !== null && comparison.marker">
          <line
            :x1="geometry.markerX"
            :x2="geometry.markerX"
            y1="10"
            y2="218"
            stroke="var(--ix-fg-3)"
            stroke-dasharray="3 3"
          />
          <text :x="geometry.markerX + 5" y="21" fill="var(--ix-fg-3)" font-size="11">
            {{ comparison.marker.label }}
          </text>
        </template>
      </g>
    </svg>
  </figure>
</template>
