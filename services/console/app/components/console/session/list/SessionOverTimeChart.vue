<script setup lang="ts">
import { computed, ref } from "vue"
import { formatGovernClock } from "@/lib/govern-format"
import { hasRetentionGap } from "@/lib/retention"
import { sampledLabel } from "@/lib/sampled-label"
import {
  sessionBucketReadout,
  sessionSeriesSummary,
  type SessionSeries,
} from "@/lib/session-content"

/**
 * Sessions over time (board 14).
 *
 * One bar per `operator.timeseries.read.v1` bucket from `metric=sessions`. The
 * route serves a single series, so the chart does not draw an ok/error split it
 * has no data for. A downsampled series says so, and buckets before
 * `covers_from` are a gap rather than zero sessions.
 *
 * The plot is drawn in a viewBox stretched to the container (bars and grid
 * only), while the axis labels are HTML. Stretching text with the plot is what
 * made the first pass unreadable at 2560, and an SVG that keeps its aspect ratio
 * cannot fill the panel's width.
 *
 * The brush is real: a pointer drag over the plot emits a bucket-aligned window,
 * the page writes it to `range`/`from`/`to` in the URL, and the same window is
 * highlighted here.
 *
 * `selectable` adds bucket inspection on top of the same plot: pointer hover or
 * click and ArrowLeft/ArrowRight/Home/End select one returned bucket and update
 * an aria-live readout. A click that moves no more than 4 px selects without
 * brushing; a drag still emits the window. The focusable plot is a group with no
 * focusable children when this is on, so nothing focusable is nested in
 * `role="img"`. With `selectable` off the markup and behaviour are unchanged.
 */
const props = withDefaults(
  defineProps<{
    series: SessionSeries
    /** Current window, for the highlight. */
    from: string | null
    to: string | null
    /** Inspect one bucket with pointer or keyboard; shows the live readout. */
    selectable?: boolean
  }>(),
  { selectable: false },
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
const barWidth = computed(() => Math.max(1, step.value * 0.76))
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

const selectionReadout = computed(() =>
  props.selectable ? sessionBucketReadout(selectedBucket.value, props.series.bucket) : "",
)

const axis = computed(() =>
  [1, 0.75, 0.5, 0.25, 0].map((fraction) => Math.round(peak.value * fraction)),
)

function tickAnchor(index: number, count: number): "start" | "end" | "middle" {
  if (index === 0) return "start"
  if (index === count - 1) return "end"
  return "middle"
}

const ticks = computed(() => {
  const list = buckets.value
  if (list.length === 0) return []
  const indexes = [
    0,
    Math.floor(list.length * 0.25),
    Math.floor(list.length * 0.5),
    Math.floor(list.length * 0.75),
    list.length - 1,
  ]
  return [...new Set(indexes)].map((index) => ({
    index,
    left: ((index + 0.5) / list.length) * 100,
    // Keep the first and last labels inside the plot instead of half-clipping
    // them against the y-axis and the panel edge.
    anchor: tickAnchor(index, list.length),
    label: formatGovernClock(list[index]!.at).replace(" UTC", ""),
  }))
})

const selection = computed(() => {
  if (dragStart.value === null || dragEnd.value === null || buckets.value.length === 0) return null
  const low = Math.min(dragStart.value, dragEnd.value)
  const high = Math.max(dragStart.value, dragEnd.value)
  return {
    x: (low / buckets.value.length) * PLOT_WIDTH,
    width: ((high - low + 1) / buckets.value.length) * PLOT_WIDTH,
  }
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
  return {
    x: (first / buckets.value.length) * PLOT_WIDTH,
    width: ((last - first + 1) / buckets.value.length) * PLOT_WIDTH,
  }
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
  if (props.selectable && !moved) return
  const low = Math.min(start, end)
  const high = Math.max(start, end)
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

const summary = computed(() => sessionSeriesSummary(props.series))
const sampled = computed(() => sampledLabel(props.series))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-2">
    <div v-if="sampled || hasGap" class="flex flex-wrap items-center justify-between gap-2 text-xs text-fg-2">
      <span v-if="hasGap && series.coversFrom" class="font-mono text-[0.6875rem] text-fg-3">retention begins {{ formatGovernClock(series.coversFrom).replace(" UTC", "") }}</span>
      <span v-if="sampled" class="font-mono text-[0.6875rem] text-fg-3">{{ sampled }}</span>
    </div>

    <div
      ref="plotRoot"
      class="flex min-w-0 gap-2"
      :role="selectable ? 'group' : 'img'"
      :aria-label="summary"
      :tabindex="selectable ? 0 : undefined"
      :data-chart-plot="selectable ? 'sessions' : undefined"
      @keydown="onKeydown"
    >
      <div class="flex h-24 flex-none flex-col justify-between text-right font-mono text-[0.625rem] leading-none text-fg-3" aria-hidden="true">
        <span v-for="value in axis" :key="value">{{ value }}</span>
      </div>

      <div class="min-w-0 flex-1">
        <div
          class="relative h-24 touch-none select-none"
          :class="selectable ? 'cursor-crosshair' : undefined"
          :data-chart-plot-surface="selectable ? 'sessions' : undefined"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerCancel"
        >
          <svg
            :viewBox="`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`"
            preserveAspectRatio="none"
            class="absolute inset-0 h-full w-full"
            aria-hidden="true"
          >
            <line
              v-for="(value, index) in axis"
              :key="`grid-${value}`"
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
                :y="PLOT_HEIGHT - (bucket.value / peak) * PLOT_HEIGHT"
                :width="barWidth"
                :height="(bucket.value / peak) * PLOT_HEIGHT"
                fill="var(--ix-viz-1)"
                opacity=".78"
                :stroke="bucket.status === 'partial' ? 'var(--ix-fg-2)' : 'none'"
                :stroke-width="bucket.status === 'partial' ? 1 : 0"
                :stroke-dasharray="bucket.status === 'partial' ? '2 2' : undefined"
                vector-effect="non-scaling-stroke"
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
          >{{ tick.label }}</span>
        </div>
      </div>
    </div>

    <p
      v-if="selectable"
      class="font-mono text-[0.6875rem] leading-4 text-fg-3"
      aria-live="polite"
      aria-atomic="true"
      data-chart-readout="sessions"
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
