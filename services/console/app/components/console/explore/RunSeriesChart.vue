<script setup lang="ts">
import { computed, ref } from "vue"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"
import { hasRetentionGap } from "@/lib/retention"
import { runSeriesSummary, type RunSeries } from "@/lib/run-series"
import { sampledLabel } from "@/lib/sampled-label"
import { bucketRangeLabel } from "@/lib/timeseries-buckets"

/**
 * Runs and errors over time (boards 11 and 12).
 *
 * One bar per bucket: the full height is the runs in that bucket and the red cap
 * is the share that errored, so neither series is read from a separate axis. The
 * series is a live `operator.timeseries.read.v1` read, and the caller owns the
 * honesty chip beside the title.
 *
 * Buckets before `covers_from` are drawn as a gap, not as zero bars, and the
 * header says where retention begins. A downsampled series says so in the header
 * whether or not the ok/error legend is rendered, so `sampled: true` is never
 * silent.
 *
 * The plot is drawn in a viewBox stretched to the container (bars and grid only)
 * while the axis labels are HTML: stretching text with the plot makes it
 * unreadable at 2560, and an SVG that keeps its aspect ratio cannot fill a panel.
 *
 * `brushable` adds the design's drag-to-select. A pointer drag emits a
 * bucket-aligned window and the caller writes it to the page's time range; the
 * identical control for a keyboard reader is the caller's From/To inputs.
 *
 * `selectable` adds bucket inspection on top of the same plot: pointer hover or
 * click and ArrowLeft/ArrowRight/Home/End select one returned bucket and update
 * an aria-live readout. The focusable plot is a group with no focusable children
 * when this is on, so the summary and the live readout are not nested inside a
 * `role="img"`. With `selectable` off the markup and behaviour are unchanged.
 */
const props = withDefaults(
  defineProps<{
    series: RunSeries
    /** Accessible name of the chart. */
    label: string
    height?: number
    /** Current window, highlighted in the plot. */
    from?: string | null
    to?: string | null
    brushable?: boolean
    /** Inspect one bucket with pointer or keyboard; shows the live readout. */
    selectable?: boolean
    /** Render the ok/error legend above the plot. The panel header owns it on Overview. */
    legend?: boolean
  }>(),
  { height: 180, from: null, to: null, brushable: false, selectable: false, legend: true },
)

const emit = defineEmits<{ brush: [window: { from: string; to: string }] }>()

const PLOT_WIDTH = 1000
const PLOT_HEIGHT = 100

const dragStart = ref<number | null>(null)
const dragEnd = ref<number | null>(null)
const selectedAt = ref<string | null>(null)
const plotRoot = ref<HTMLElement | null>(null)

const buckets = computed(() => props.series.buckets)
const step = computed(() => (buckets.value.length > 0 ? PLOT_WIDTH / buckets.value.length : PLOT_WIDTH))
const barWidth = computed(() => Math.max(1, step.value * 0.72))
const peak = computed(() => Math.max(1, props.series.maximum))

/** Resolve the selected timestamp against the current series, so a refresh keeps identity. */
const selectedIndex = computed(() => {
  if (!selectedAt.value) return null
  const index = buckets.value.findIndex((bucket) => bucket.at === selectedAt.value)
  return index >= 0 ? index : null
})

const selectedBucket = computed(() => {
  const index = selectedIndex.value
  return index === null ? null : (buckets.value[index] ?? null)
})

function bucketInspectionStatus(status: string): string {
  if (status === "still-open") return " · still open"
  if (status === "partial") return " · partial bucket"
  return " · covered"
}

const selectionReadout = computed(() => {
  if (!props.selectable) return ""
  const bucket = selectedBucket.value
  if (!bucket) return "Select a bucket to inspect · use Left and Right arrow keys"
  const range = bucketRangeLabel(bucket.at, props.series.bucket)
  if (!bucket.covered) return `${range} · gap before retention`
  const status = bucketInspectionStatus(bucket.status)
  return `${range} · ${formatGovernNumber(bucket.total)} run${bucket.total === 1 ? "" : "s"} · ${formatGovernNumber(bucket.error)} error${bucket.error === 1 ? "" : "s"}${status}`
})

const axis = computed(() => [1, 0.75, 0.5, 0.25, 0].map((fraction) => Math.round(peak.value * fraction)))

const ticks = computed(() => {
  const list = buckets.value
  if (list.length === 0) return []
  const indexes = [0, Math.floor(list.length * 0.25), Math.floor(list.length * 0.5), Math.floor(list.length * 0.75), list.length - 1]
  return [...new Set(indexes)].map((index) => ({
    index,
    left: ((index + 0.5) / list.length) * 100,
    anchor: index === 0 ? "start" : index === list.length - 1 ? "end" : "middle",
    label: formatGovernClock(list[index]!.at).replace(" UTC", ""),
  }))
})

const selection = computed(() => {
  if (dragStart.value === null || dragEnd.value === null || buckets.value.length === 0) return null
  const low = Math.min(dragStart.value, dragEnd.value)
  const high = Math.max(dragStart.value, dragEnd.value)
  return { x: (low / buckets.value.length) * PLOT_WIDTH, width: ((high - low + 1) / buckets.value.length) * PLOT_WIDTH }
})

/** Index of the first covered bucket, or -1 when retention begins after the window. */
const firstCovered = computed(() => buckets.value.findIndex((bucket) => bucket.covered))
const hasGap = computed(() => hasRetentionGap(props.series, props.series.buckets))
const retentionX = computed(() => {
  const index = firstCovered.value
  if (index < 0) return PLOT_WIDTH
  return (index / buckets.value.length) * PLOT_WIDTH
})

/** Right edge of the bucket that is genuinely still filling, or null. */
const openX = computed(() => {
  for (let index = buckets.value.length - 1; index >= 0; index -= 1) {
    if (buckets.value[index]?.status === "still-open") return ((index + 1) / buckets.value.length) * PLOT_WIDTH
  }
  return null
})

const rangeHighlight = computed(() => {
  if ((!props.from && !props.to) || buckets.value.length === 0) return null
  const from = props.from ? Date.parse(props.from) : Number.NEGATIVE_INFINITY
  const to = props.to ? Date.parse(props.to) : Number.POSITIVE_INFINITY
  const covered = buckets.value
    .map((bucket, index) => ({ bucket, index }))
    .filter(({ bucket }) => {
      const at = Date.parse(bucket.at)
      return at >= from && at < to
    })
  if (covered.length === 0) return null
  const first = covered[0]!.index
  const last = covered[covered.length - 1]!.index
  return { x: (first / buckets.value.length) * PLOT_WIDTH, width: ((last - first + 1) / buckets.value.length) * PLOT_WIDTH }
})

function indexAt(event: PointerEvent): number {
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const ratio = (box.width === 0 ? 0 : (event.clientX - box.left) / box.width) as number
  return Math.max(0, Math.min(buckets.value.length - 1, Math.floor(ratio * buckets.value.length)))
}

let pointerId: number | null = null
let pointerDownX: number | null = null
let pointerMoved = false

function selectBucket(index: number): void {
  if (!props.selectable || buckets.value.length === 0) return
  const clamped = Math.max(0, Math.min(buckets.value.length - 1, index))
  selectedAt.value = buckets.value[clamped]?.at ?? null
}

function onPointerDown(event: PointerEvent): void {
  if (buckets.value.length === 0) return
  if (props.selectable) {
    selectBucket(indexAt(event))
    plotRoot.value?.focus({ preventScroll: true })
  }
  if (!props.brushable) return
  pointerId = event.pointerId
  pointerDownX = event.clientX
  pointerMoved = false
  dragStart.value = indexAt(event)
  dragEnd.value = dragStart.value
  ;(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId)
}

function onPointerMove(event: PointerEvent): void {
  if (pointerId !== null) {
    if (pointerDownX !== null && Math.abs(event.clientX - pointerDownX) > 4) pointerMoved = true
    dragEnd.value = indexAt(event)
    if (props.selectable) selectBucket(dragEnd.value)
    return
  }
  if (props.selectable) selectBucket(indexAt(event))
}

function onPointerUp(event: PointerEvent): void {
  if (pointerId === null) return
  const start = dragStart.value
  const end = indexAt(event)
  const moved = pointerMoved
  pointerId = null
  pointerDownX = null
  pointerMoved = false
  dragStart.value = null
  dragEnd.value = null
  if (props.selectable) selectBucket(end)
  if (start === null) return
  const low = Math.min(start, end)
  const high = Math.max(start, end)
  // A press without movement past the threshold is bucket inspection, not a
  // brush, even when a 1–2 px jitter crosses a bucket boundary.
  if (!moved) return
  const first = buckets.value[low]
  const after = buckets.value[high + 1]?.at ?? props.series.to
  if (!first || !after) return
  if (Date.parse(first.at) >= Date.parse(after)) return
  emit("brush", { from: first.at, to: after })
}

function onPointerCancel(): void {
  pointerId = null
  pointerDownX = null
  pointerMoved = false
  dragStart.value = null
  dragEnd.value = null
}

function onKeydown(event: KeyboardEvent): void {
  if (!props.selectable || buckets.value.length === 0) return
  const last = buckets.value.length - 1
  const current = selectedIndex.value
  let next: number | null = null
  if (event.key === "ArrowRight") next = current === null ? 0 : Math.min(last, current + 1)
  else if (event.key === "ArrowLeft") next = current === null ? last : Math.max(0, current - 1)
  else if (event.key === "Home") next = 0
  else if (event.key === "End") next = last
  if (next === null) return
  event.preventDefault()
  selectBucket(next)
}

const sampled = computed(() => sampledLabel(props.series))

const summary = computed(() => runSeriesSummary(props.series, props.label))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-2">
    <div v-if="legend || sampled || hasGap" class="flex flex-wrap items-center justify-between gap-2 text-xs text-fg-2">
      <div class="flex items-center gap-4">
        <template v-if="legend">
          <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-viz-1" aria-hidden="true" />ok</span>
          <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-crit" aria-hidden="true" />error</span>
        </template>
        <span v-if="hasGap && series.coversFrom" class="font-mono text-[0.6875rem] text-fg-3">retention begins {{ formatGovernClock(series.coversFrom).replace(" UTC", "") }}</span>
      </div>
      <span v-if="sampled" class="font-mono text-[0.6875rem] text-fg-3">{{ sampled }}</span>
    </div>

    <div
      ref="plotRoot"
      class="flex min-w-0 gap-2 rounded-sm"
      :role="selectable ? 'group' : 'img'"
      :aria-label="summary"
      :tabindex="selectable ? 0 : undefined"
      :data-chart-plot="selectable ? 'runs' : undefined"
      @keydown="onKeydown"
    >
      <div
        class="flex flex-none flex-col justify-between text-right font-mono text-[0.625rem] leading-none text-fg-3"
        :style="{ height: `${height}px` }"
        aria-hidden="true"
      >
        <span v-for="value in axis" :key="value">{{ value }}</span>
      </div>

      <div class="min-w-0 flex-1">
        <div
          class="relative touch-none select-none"
          :class="[brushable && 'cursor-crosshair', selectable && !brushable && 'cursor-pointer']"
          :style="{ height: `${height}px` }"
          :data-chart-plot-surface="selectable ? 'runs' : undefined"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerCancel"
        >
          <svg :viewBox="`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`" preserveAspectRatio="none" class="absolute inset-0 h-full w-full" aria-hidden="true">
            <line
              v-for="(value, index) in axis"
              :key="`grid-${value}-${index}`"
              x1="0"
              :x2="PLOT_WIDTH"
              :y1="(index / (axis.length - 1)) * PLOT_HEIGHT"
              :y2="(index / (axis.length - 1)) * PLOT_HEIGHT"
              stroke="var(--ix-line-subtle)"
              vector-effect="non-scaling-stroke"
            />
            <line
              v-if="hasGap"
              :x1="retentionX"
              :x2="retentionX"
              y1="0"
              :y2="PLOT_HEIGHT"
              stroke="var(--ix-fg-3)"
              stroke-dasharray="2 2"
              vector-effect="non-scaling-stroke"
              opacity=".6"
            />
            <!-- Dashed edge: the bucket is still filling, not a finished bar. -->
            <line
              v-if="openX !== null"
              :x1="openX"
              :x2="openX"
              y1="0"
              :y2="PLOT_HEIGHT"
              stroke="var(--ix-fg-2)"
              stroke-dasharray="3 2"
              vector-effect="non-scaling-stroke"
            />
            <g v-for="(bucket, index) in buckets" :key="bucket.at">
              <rect
                v-if="bucket.covered"
                :x="index * step + (step - barWidth) / 2"
                :y="PLOT_HEIGHT - (bucket.total / peak) * PLOT_HEIGHT"
                :width="barWidth"
                :height="(bucket.total / peak) * PLOT_HEIGHT"
                fill="var(--ix-viz-1)"
                opacity=".78"
                :stroke="bucket.status === 'partial' ? 'var(--ix-fg-2)' : 'none'"
                :stroke-width="bucket.status === 'partial' ? 1 : 0"
                :stroke-dasharray="bucket.status === 'partial' ? '2 2' : undefined"
                vector-effect="non-scaling-stroke"
                rx="1"
              />
              <rect
                v-if="bucket.covered && bucket.error > 0"
                :x="index * step + (step - barWidth) / 2"
                :y="PLOT_HEIGHT - (bucket.total / peak) * PLOT_HEIGHT"
                :width="barWidth"
                :height="Math.max(1.5, (bucket.error / peak) * PLOT_HEIGHT)"
                fill="var(--ix-crit)"
                rx="1"
              />
            </g>
            <rect
              v-if="selectedBucket && selectedIndex !== null"
              :x="selectedIndex * step"
              y="0"
              :width="step"
              :height="PLOT_HEIGHT"
              fill="var(--ix-oxide)"
              fill-opacity=".14"
              stroke="var(--ix-oxide)"
              stroke-width="1"
              vector-effect="non-scaling-stroke"
            />
            <rect
              v-if="rangeHighlight"
              :x="rangeHighlight.x"
              y="0"
              :width="rangeHighlight.width"
              :height="PLOT_HEIGHT"
              fill="var(--ix-fg-1)"
              opacity=".07"
              stroke="var(--ix-fg-3)"
              vector-effect="non-scaling-stroke"
            />
            <rect
              v-if="selection"
              :x="selection.x"
              y="0"
              :width="selection.width"
              :height="PLOT_HEIGHT"
              fill="var(--ix-oxide)"
              opacity=".22"
            />
          </svg>
        </div>

        <div class="relative mt-1 h-4 font-mono text-[0.625rem] leading-4 text-fg-3" aria-hidden="true">
          <span
            v-for="tick in ticks"
            :key="tick.index"
            class="absolute whitespace-nowrap"
            :class="tick.anchor === 'start' ? '' : tick.anchor === 'end' ? '-translate-x-full' : '-translate-x-1/2'"
            :style="{ left: `${tick.left}%` }"
            >{{ tick.label }}</span
          >
        </div>
      </div>
    </div>

    <p
      v-if="selectable"
      class="font-mono text-[0.6875rem] leading-4 text-fg-3"
      aria-live="polite"
      aria-atomic="true"
      data-chart-readout="runs"
    >
      {{ selectionReadout }}
    </p>
  </div>
</template>

<style scoped>
[data-chart-plot]:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}
</style>
