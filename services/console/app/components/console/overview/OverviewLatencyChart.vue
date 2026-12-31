<script setup lang="ts">
import { computed, ref } from "vue"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"
import { formatDuration } from "@/lib/format"
import type { LatencySeries } from "@/lib/latency-series"
import { hasRetentionGap } from "@/lib/retention"
import { latencyGeometry, type LatencyAxisPoint } from "@/lib/latency-geometry"
import { bucketRangeLabel } from "@/lib/timeseries-buckets"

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
 *
 * Pointer hover/click and ArrowLeft/ArrowRight/Home/End inspect the served
 * readings only: a gap is never selected because no point was returned for it.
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
const selectedAt = ref<string | null>(null)

/** Resolve the selected timestamp against refreshed points, not a stale index. */
const selectedIndex = computed(() => {
  if (!selectedAt.value) return null
  const index = points.value.findIndex((point) => point.at === selectedAt.value)
  return index >= 0 ? index : null
})

const selectedPoint = computed(() => {
  const index = selectedIndex.value
  if (index === null) return null
  const point = points.value[index]!
  const source = props.series.points.find((entry) => entry.at === point.at) ?? null
  return { point, source }
})

function bucketStatusLabel(status: string | undefined): string {
  if (status === "still-open") return " · still open"
  if (status === "partial") return " · partial bucket"
  return ""
}

const selectionReadout = computed(() => {
  const selected = selectedPoint.value
  if (!selected) return "Select a point to inspect · use Left and Right arrow keys"
  const range = bucketRangeLabel(selected.point.at, props.series.bucket)
  const status = bucketStatusLabel(selected.source?.status)
  return `${range} · p50 ${formatDuration(selected.point.p50)} · p95 ${formatDuration(selected.point.p95)}${status}`
})

function nearestIndex(event: PointerEvent): number | null {
  const list = points.value
  if (list.length === 0) return null
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
  if (box.width === 0) return null
  const svgX = ((event.clientX - box.left) / box.width) * WIDTH
  const fraction = (svgX - LEFT) / (RIGHT - LEFT)
  let best = 0
  let bestDistance = Number.POSITIVE_INFINITY
  for (let index = 0; index < list.length; index += 1) {
    const distance = Math.abs(list[index]!.fraction - fraction)
    if (distance < bestDistance) {
      bestDistance = distance
      best = index
    }
  }
  return best
}

function selectPoint(index: number | null): void {
  if (index === null) return
  selectedAt.value = points.value[index]?.at ?? null
}

function onPointerMove(event: PointerEvent): void {
  selectPoint(nearestIndex(event))
}

function onPointerDown(event: PointerEvent): void {
  const index = nearestIndex(event)
  const target = event.currentTarget as HTMLElement
  target.focus({ preventScroll: true })
  selectPoint(index)
}

function onKeydown(event: KeyboardEvent): void {
  const list = points.value
  if (list.length === 0) return
  const last = list.length - 1
  const current = selectedIndex.value
  let next: number | null = null
  if (event.key === "ArrowRight") next = current === null ? 0 : Math.min(last, current + 1)
  else if (event.key === "ArrowLeft") next = current === null ? last : Math.max(0, current - 1)
  else if (event.key === "Home") next = 0
  else if (event.key === "End") next = last
  if (next === null) return
  event.preventDefault()
  selectPoint(next)
}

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
  <div class="flex min-w-0 flex-col gap-2">
    <button
      type="button"
      class="block min-w-0 w-full rounded-sm border-0 bg-transparent p-0 text-left"
      :aria-label="`${summary} Use Left and Right arrow keys to inspect a point.`"
      data-chart-plot="latency"
      data-chart-plot-surface="latency"
      @pointermove="onPointerMove"
      @pointerdown="onPointerDown"
      @keydown="onKeydown"
    >
      <svg
        :viewBox="`0 0 ${WIDTH} ${HEIGHT}`"
        class="block h-auto w-full"
        aria-hidden="true"
      >
        <g>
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
        <g v-if="selectedPoint">
          <line
            :x1="x(selectedPoint.point.fraction)"
            :x2="x(selectedPoint.point.fraction)"
            :y1="TOP"
            :y2="BOTTOM"
            stroke="var(--ix-oxide)"
            stroke-width="1"
            stroke-dasharray="2 2"
          />
          <circle
            :cx="x(selectedPoint.point.fraction)"
            :cy="y(selectedPoint.point.p50)"
            r="4"
            fill="var(--ix-surface)"
            stroke="var(--ix-viz-1)"
            stroke-width="2"
          />
          <circle
            :cx="x(selectedPoint.point.fraction)"
            :cy="y(selectedPoint.point.p95)"
            r="4"
            fill="var(--ix-surface)"
            stroke="var(--ix-warn)"
            stroke-width="2"
          />
        </g>
          <text
            v-for="tick in ticks"
            :key="`tick-${tick.at}`"
            :x="tick.x"
            :y="BOTTOM + 17"
            :text-anchor="tick.anchor"
          >{{ tick.label }}</text>
        </g>
      </svg>
    </button>

    <p
      class="font-mono text-[0.6875rem] leading-4 text-fg-3"
      aria-live="polite"
      aria-atomic="true"
      data-chart-readout="latency"
    >
      {{ selectionReadout }}
    </p>
  </div>
</template>

<style scoped>
svg text {
  font-family: var(--font-mono);
  font-size: 11px;
  fill: var(--ix-fg-3);
}

[data-chart-plot="latency"]:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}
</style>
