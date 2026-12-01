<script setup lang="ts">
import { computed } from "vue"

/**
 * A board-style line chart (boards 43, 44, 45) built on the same approach as
 * `SessionOverTimeChart`: the plot is an SVG in a stretched viewBox, while the
 * axis labels are HTML. Stretching text with the plot is what makes an SVG-only
 * chart unreadable at 2560, and an SVG that keeps its aspect ratio cannot fill a
 * panel.
 *
 * No charting dependency is added. The component takes numbers only; every label
 * is passed in, so a page cannot accidentally plot an unlabelled series and a
 * fixture cannot leak into it.
 *
 * Accessibility: the plot carries a text alternative naming the series and the
 * window, the threshold is described in the same sentence, and the legend the
 * page renders beside it is real text, so colour is never the only signal.
 */
export type BoardSeriesTone = "viz-1" | "viz-2" | "viz-3" | "crit" | "muted"

export type BoardSeries = {
  key: string
  label: string
  values: number[]
  tone?: BoardSeriesTone
}

export type BoardTick = { value: number; label: string }

const props = withDefaults(
  defineProps<{
    series: BoardSeries[]
    /** Y ticks in display order, highest first. The scale is their range. */
    yTicks: BoardTick[]
    /** X tick labels, spread evenly under the plot (first at the left edge). */
    xTicks: string[]
    /** Optional dashed reference line, e.g. "limit pace" or "alert threshold". */
    threshold?: { value: number; label: string } | null
    /** Required text summary of what is plotted. */
    label: string
    height?: number
  }>(),
  { threshold: null, height: 220 },
)

const WIDTH = 1000
const TONES: Record<BoardSeriesTone, string> = {
  "viz-1": "var(--ix-viz-1)",
  "viz-2": "var(--ix-viz-2)",
  "viz-3": "var(--ix-viz-3)",
  crit: "var(--ix-crit)",
  muted: "var(--ix-fg-3)",
}

const scale = computed(() => {
  const values = props.yTicks.map((tick) => tick.value)
  const max = values.length ? Math.max(...values) : 1
  const min = values.length ? Math.min(...values) : 0
  return { max, min, span: max - min || 1 }
})

function yFor(value: number): number {
  const clamped = Math.min(scale.value.max, Math.max(scale.value.min, value))
  return Number((((scale.value.max - clamped) / scale.value.span) * 100).toFixed(3))
}

function pathFor(values: number[]): string {
  if (values.length === 0) return ""
  const step = values.length > 1 ? WIDTH / (values.length - 1) : 0
  return values
    .map((value, index) => {
      const x = Number((index * step).toFixed(2))
      return `${index === 0 ? "M" : "L"}${x},${yFor(value).toFixed(2)}`
    })
    .join(" ")
}

const lines = computed(() =>
  props.series.map((entry) => ({
    key: entry.key,
    path: pathFor(entry.values),
    stroke: TONES[entry.tone ?? "viz-1"],
  })),
)

const thresholdTop = computed(() => {
  if (!props.threshold) return null
  return `${yFor(props.threshold.value)}%`
})

const hasData = computed(() =>
  props.series.some((entry) => entry.values.some((value) => Number.isFinite(value))),
)
</script>

<template>
  <figure class="board-chart" :style="{ '--chart-height': `${height}px` }">
    <div class="board-chart-body">
      <div class="board-chart-y" aria-hidden="true">
        <span v-for="tick in yTicks" :key="tick.value" :style="{ top: `${yFor(tick.value)}%` }">
          {{ tick.label }}
        </span>
      </div>
      <div class="board-chart-plot">
        <svg
          class="board-chart-svg"
          :viewBox="`0 0 ${WIDTH} 100`"
          preserveAspectRatio="none"
          role="img"
          :aria-label="label"
          focusable="false"
        >
          <line
            v-for="tick in yTicks"
            :key="`grid-${tick.value}`"
            class="board-chart-grid"
            x1="0"
            x2="1000"
            :y1="yFor(tick.value)"
            :y2="yFor(tick.value)"
          />
          <line
            v-if="threshold"
            class="board-chart-threshold"
            x1="0"
            x2="1000"
            :y1="yFor(threshold.value)"
            :y2="yFor(threshold.value)"
          />
          <path
            v-for="line in lines"
            :key="line.key"
            class="board-chart-line"
            :d="line.path"
            :stroke="line.stroke"
          />
        </svg>
        <span
          v-if="threshold && thresholdTop"
          class="board-chart-threshold-label"
          :style="{ top: thresholdTop }"
          aria-hidden="true"
        >{{ threshold.label }}</span>
        <p v-if="!hasData" class="board-chart-empty">No series is recorded for this window.</p>
      </div>
    </div>
    <div class="board-chart-x" aria-hidden="true">
      <span v-for="(tick, index) in xTicks" :key="`${tick}-${index}`">{{ tick }}</span>
    </div>
  </figure>
</template>

<style scoped>
.board-chart {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  margin: 0;
}

.board-chart-body {
  display: flex;
  min-width: 0;
  gap: 0.5rem;
}

.board-chart-y {
  position: relative;
  width: 4.25rem;
  flex: none;
  height: var(--chart-height);
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  color: var(--ix-fg-3);
}

/* Each label sits on its gridline: `justify-between` drifts once the labels
   differ in height, which is what makes a chart's axis read wrong. */
.board-chart-y span {
  position: absolute;
  right: 0.25rem;
  transform: translateY(-50%);
}

.board-chart-plot {
  position: relative;
  min-width: 0;
  flex: 1;
  height: var(--chart-height);
}

.board-chart-svg {
  display: block;
  width: 100%;
  height: 100%;
  overflow: visible;
}

.board-chart-grid {
  stroke: var(--ix-line-subtle);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}

.board-chart-threshold {
  stroke: var(--ix-warn);
  stroke-width: 1;
  stroke-dasharray: 4 4;
  opacity: 0.8;
  vector-effect: non-scaling-stroke;
}

.board-chart-line {
  fill: none;
  stroke-width: 1.6;
  stroke-linejoin: round;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}

.board-chart-threshold-label {
  position: absolute;
  right: 0;
  transform: translateY(-135%);
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  color: var(--ix-warn);
  white-space: nowrap;
  /* The line runs through the label at some series shapes; the surface keeps it
     readable without hiding the threshold it names. */
  background: var(--ix-surface);
  padding: 0 0.125rem;
}

.board-chart-x {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  padding-left: 4.75rem;
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-3);
}

.board-chart-x span:first-child {
  text-align: left;
}

.board-chart-x span:last-child {
  text-align: right;
}

.board-chart-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.8125rem;
  color: var(--ix-fg-3);
}
</style>
