<script setup lang="ts">
import { computed, ref } from "vue"
import { formatGovernClock } from "@/lib/govern-format"
import { hasRetentionGap } from "@/lib/retention"
import { sampledLabel } from "@/lib/sampled-label"
import { sessionSeriesSummary, type SessionSeries } from "@/lib/session-content"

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
 */
const props = defineProps<{
  series: SessionSeries
  /** Current window, for the highlight. */
  from: string | null
  to: string | null
}>()

const emit = defineEmits<{ brush: [window: { from: string; to: string }] }>()

const PLOT_WIDTH = 1000
const PLOT_HEIGHT = 100

const dragStart = ref<number | null>(null)
const dragEnd = ref<number | null>(null)

const buckets = computed(() => props.series.buckets)
const step = computed(() => (buckets.value.length > 0 ? PLOT_WIDTH / buckets.value.length : PLOT_WIDTH))
const barWidth = computed(() => Math.max(1, step.value * 0.76))
const peak = computed(() => Math.max(1, props.series.maximum))

const axis = computed(() =>
  [1, 0.75, 0.5, 0.25, 0].map((fraction) => Math.round(peak.value * fraction)),
)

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
    anchor: index === 0 ? "start" : index === list.length - 1 ? "end" : "middle",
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
  const ratio = (event.clientX - box.left) / box.width
  const index = Math.floor(ratio * buckets.value.length)
  return Math.max(0, Math.min(buckets.value.length - 1, index))
}

let pointerId: number | null = null

function onPointerDown(event: PointerEvent): void {
  if (buckets.value.length === 0) return
  pointerId = event.pointerId
  dragStart.value = indexAt(event)
  dragEnd.value = dragStart.value
  ;(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId)
}

function onPointerMove(event: PointerEvent): void {
  if (pointerId === null) return
  dragEnd.value = indexAt(event)
}

function onPointerUp(event: PointerEvent): void {
  if (pointerId === null) return
  const start = dragStart.value
  const end = indexAt(event)
  pointerId = null
  dragStart.value = null
  dragEnd.value = null
  if (start === null) return
  const low = Math.min(start, end)
  const high = Math.max(start, end)
  const first = buckets.value[low]
  const after = buckets.value[high + 1]?.at ?? props.series.to
  if (!first || !after) return
  if (Date.parse(first.at) >= Date.parse(after)) return
  emit("brush", { from: first.at, to: after })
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

    <div class="flex min-w-0 gap-2" role="img" :aria-label="summary">
      <div class="flex h-24 flex-none flex-col justify-between text-right font-mono text-[0.625rem] leading-none text-fg-3">
        <span v-for="value in axis" :key="value">{{ value }}</span>
      </div>

      <div class="min-w-0 flex-1">
        <div class="relative h-24 touch-none select-none" @pointerdown="onPointerDown" @pointermove="onPointerMove" @pointerup="onPointerUp" @pointercancel="onPointerUp">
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
              fill="var(--ix-accent)"
              opacity=".18"
            />
          </svg>
        </div>

        <div class="relative mt-1 h-4 font-mono text-[0.625rem] leading-4 text-fg-3">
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
  </div>
</template>
