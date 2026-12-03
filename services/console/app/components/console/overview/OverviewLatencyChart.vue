<script setup lang="ts">
import { computed } from "vue"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"
import { formatDuration } from "@/lib/format"
import type { LatencySeries } from "@/lib/latency-series"
import { hasRetentionGap } from "@/lib/retention"
import { latencyGeometry, type LatencyAxisPoint } from "@/lib/latency-geometry"

/**
 * The Latency panel's chart (board 11): p50 and p95 as two lines on one time
 * axis, p50 in `viz-1` and p95 in `warn`, with a millisecond axis on the left.
 *
 * The board draws no bars here, so neither does this: a bar per bin would read
 * as a distribution, which the panel is not claiming. Points before
 * `covers_from` are a retention gap and are not drawn, so a missing bucket is
 * never a zero-millisecond line.
 *
 * The API omits a percentile bucket that had no observations, so a point sits
 * at its elapsed time within `from`/`to`, not at its array index, and the line
 * breaks between two readings that are not adjacent buckets. An idle hour is a
 * gap in the plot rather than a straight line through it. The geometry is fixed
 * (662×250, 58px axis gutter) and scales with the panel, so the panel is the
 * board's size at the design width.
 */
const props = defineProps<{ series: LatencySeries }>()

const WIDTH = 662
const HEIGHT = 250
const LEFT = 76
const RIGHT = 654
const TOP = 10
const BOTTOM = 228

const geometry = computed(() => latencyGeometry(props.series))
const points = computed(() => geometry.value.points)

const peak = computed(() => {
  const raw = Math.max(1, props.series.maximum)
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].find((multiple) => raw <= multiple * magnitude) ?? 10
  return step * magnitude
})

const axis = computed(() => [0, 0.25, 0.5, 0.75, 1].map((fraction) => Math.round(peak.value * fraction)))

function y(value: number): number {
  return BOTTOM - (value / peak.value) * (BOTTOM - TOP)
}

/** x is elapsed time within `from`/`to`, never an index into the readings present. */
function x(fraction: number): number {
  return LEFT + fraction * (RIGHT - LEFT)
}

function pathOf(run: LatencyAxisPoint[], key: "p50" | "p95"): string {
  return run
    .map((point, index) => `${index === 0 ? "M" : "L"}${x(point.fraction).toFixed(1)},${y(point[key]).toFixed(1)}`)
    .join(" ")
}

/* One path per contiguous run: the gap between two runs is drawn as a gap. */
const p50Paths = computed(() => geometry.value.runs.filter((run) => run.length > 1).map((run) => pathOf(run, "p50")))
const p95Paths = computed(() => geometry.value.runs.filter((run) => run.length > 1).map((run) => pathOf(run, "p95")))

const ticks = computed(() =>
  geometry.value.ticks.map((tick) => ({
    at: tick.at,
    x: x(tick.fraction),
    anchor: tick.anchor,
    label: formatGovernClock(tick.at).replace(" UTC", ""),
  })),
)

const summary = computed(() => {
  const list = points.value
  if (list.length === 0) return "Latency: no bucket in this window reported a latency percentile, so no line is drawn."
  const last = list[list.length - 1]!
  const gap = props.series.coversFrom && hasRetentionGap(props.series, props.series.points)
    ? ` Retention begins at ${props.series.coversFrom}; earlier buckets are a gap.`
    : ""
  return `Latency: p50 ${formatDuration(last.p50)} and p95 ${formatDuration(last.p95)} across ${list.length} ${props.series.bucket} buckets.${gap}`
})
</script>

<template>
  <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" class="block h-auto w-full" role="img" :aria-label="summary">
    <g aria-hidden="true">
      <template v-for="(value, index) in axis" :key="`grid-${index}`">
        <line :x1="LEFT" :x2="RIGHT" :y1="y(value)" :y2="y(value)" stroke="var(--ix-line-subtle)" />
        <text :x="LEFT - 6" :y="y(value) + 4" text-anchor="end">{{ formatGovernNumber(value) }} ms</text>
      </template>
      <path
        v-for="(path, index) in p50Paths"
        :key="`p50-path-${index}`"
        :d="path"
        fill="none"
        stroke="var(--ix-viz-1)"
        stroke-width="1.6"
      />
      <path
        v-for="(path, index) in p95Paths"
        :key="`p95-path-${index}`"
        :d="path"
        fill="none"
        stroke="var(--ix-warn)"
        stroke-width="1.6"
      />
      <circle
        v-for="point in points"
        :key="`p50-${point.at}`"
        :cx="x(point.fraction)"
        :cy="y(point.p50)"
        r="2"
        fill="var(--ix-viz-1)"
      />
      <circle
        v-for="point in points"
        :key="`p95-${point.at}`"
        :cx="x(point.fraction)"
        :cy="y(point.p95)"
        r="2"
        fill="var(--ix-warn)"
      />
      <text
        v-for="tick in ticks"
        :key="`tick-${tick.at}`"
        :x="tick.x"
        :y="BOTTOM + 17"
        :text-anchor="tick.anchor"
      >{{ tick.label }}</text>
    </g>
  </svg>
</template>

<style scoped>
svg text {
  font-family: var(--font-mono);
  font-size: 11px;
  fill: var(--ix-fg-3);
}
</style>
