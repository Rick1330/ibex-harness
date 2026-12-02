<script setup lang="ts">
import { computed } from "vue"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"
import { formatDuration } from "@/lib/format"
import type { LatencySeries } from "@/lib/latency-series"

/**
 * The Latency panel's chart (board 11): p50 and p95 as two lines on one time
 * axis, p50 in `viz-1` and p95 in `warn`, with a millisecond axis on the left.
 *
 * The board draws no bars here, so neither does this: a bar per bin would read
 * as a distribution, which the panel is not claiming. Points before
 * `covers_from` are a retention gap and are not drawn, so a missing bucket is
 * never a zero-millisecond line. The geometry is fixed (662×250, 58px axis
 * gutter) and scales with the panel, so the panel is the board's size at the
 * design width.
 */
const props = defineProps<{ series: LatencySeries }>()

const WIDTH = 662
const HEIGHT = 250
const LEFT = 76
const RIGHT = 654
const TOP = 10
const BOTTOM = 228

const points = computed(() => props.series.points.filter((point) => point.covered))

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

function x(index: number): number {
  if (points.value.length <= 1) return (LEFT + RIGHT) / 2
  return LEFT + (index / (points.value.length - 1)) * (RIGHT - LEFT)
}

const p50Path = computed(() =>
  points.value.map((point, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(1)},${y(point.p50).toFixed(1)}`).join(" "),
)
const p95Path = computed(() =>
  points.value.map((point, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(1)},${y(point.p95).toFixed(1)}`).join(" "),
)

const ticks = computed(() => {
  const list = points.value
  if (list.length === 0) return []
  const indexes = [0, Math.floor((list.length - 1) * 0.25), Math.floor((list.length - 1) * 0.5), Math.floor((list.length - 1) * 0.75), list.length - 1]
  return [...new Set(indexes)].map((index) => ({
    index,
    x: index === 0 ? LEFT : index === list.length - 1 ? RIGHT : x(index),
    anchor: index === 0 ? "start" : index === list.length - 1 ? "end" : "middle",
    label: formatGovernClock(list[index]!.at).replace(" UTC", ""),
  }))
})

const summary = computed(() => {
  const list = points.value
  if (list.length === 0) return "Latency: no bucket in this window reported a latency percentile, so no line is drawn."
  const last = list[list.length - 1]!
  const gap = props.series.coversFrom && list.length < props.series.points.length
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
      <path v-if="points.length > 1" :d="p50Path" fill="none" stroke="var(--ix-viz-1)" stroke-width="1.6" />
      <path v-if="points.length > 1" :d="p95Path" fill="none" stroke="var(--ix-warn)" stroke-width="1.6" />
      <circle
        v-for="(point, index) in points"
        :key="`p50-${point.at}`"
        :cx="x(index)"
        :cy="y(point.p50)"
        r="2"
        fill="var(--ix-viz-1)"
      />
      <circle
        v-for="(point, index) in points"
        :key="`p95-${point.at}`"
        :cx="x(index)"
        :cy="y(point.p95)"
        r="2"
        fill="var(--ix-warn)"
      />
      <text
        v-for="tick in ticks"
        :key="`tick-${tick.index}`"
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
