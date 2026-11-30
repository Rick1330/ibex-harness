<script setup lang="ts">
import { computed } from "vue"
import { axisTicks } from "@/lib/agent-content"
import { formatGovernClock } from "@/lib/govern-format"
import { formatSessionLatency } from "@/lib/session-list"

/**
 * `Latency by directive version` (board 26).
 *
 * One line per directive version, plus the p95 budget as a dashed rule, drawn from
 * the proposed activity contract. The accessible name states each version's last
 * value and the budget, so the comparison survives without the picture.
 */
const props = withDefaults(
  defineProps<{
    series: { version: string; latency_ms: number[] }[]
    from: string
    bucketMinutes: number
    budgetMs: number
    label: string
  }>(),
  {},
)

const WIDTH = 760
const HEIGHT = 190
const PAD = { top: 10, right: 8, bottom: 24, left: 52 }
const plotWidth = WIDTH - PAD.left - PAD.right
const plotHeight = HEIGHT - PAD.top - PAD.bottom

const maximum = computed(() => {
  const values = props.series.flatMap((entry) => entry.latency_ms)
  return Math.max(1, props.budgetMs, ...values) * 1.08
})

const to = computed(() => {
  const length = Math.max(1, props.series[0]?.latency_ms.length ?? 1)
  const start = Date.parse(props.from)
  return Number.isFinite(start)
    ? new Date(start + length * props.bucketMinutes * 60_000).toISOString()
    : props.from
})

const lines = computed(() =>
  props.series.map((entry, index) => {
    const values = entry.latency_ms
    const step = values.length > 1 ? plotWidth / (values.length - 1) : 0
    const points = values.map((value, position) => {
      const x = PAD.left + position * step
      const y = PAD.top + plotHeight - (value / maximum.value) * plotHeight
      return { x: Number(x.toFixed(2)), y: Number(y.toFixed(2)) }
    })
    return {
      version: entry.version,
      color: `var(--ix-viz-${(index % 5) + 1})`,
      path: points.map((point, position) => `${position === 0 ? "M" : "L"}${point.x},${point.y}`).join(" "),
      last: values[values.length - 1] ?? 0,
    }
  }),
)

const budgetY = computed(() => PAD.top + plotHeight - (props.budgetMs / maximum.value) * plotHeight)
const yTicks = computed(() =>
  [0, 0.25, 0.5, 0.75, 1].map((share) => ({
    y: PAD.top + plotHeight - share * plotHeight,
    label: formatSessionLatency(Math.round(maximum.value * share)),
  })),
)
const xTicks = computed(() =>
  axisTicks(props.from, to.value, 5).map((tick, index) => ({
    x: PAD.left + (plotWidth * index) / 4,
    label: formatGovernClock(tick).replace(" UTC", ""),
  })),
)

const summary = computed(
  () =>
    `${props.label}: ${lines.value.map((line) => `${line.version} ends at ${formatSessionLatency(line.last)}`).join("; ")}; p95 budget ${formatSessionLatency(props.budgetMs)}.`,
)
</script>

<template>
  <div class="flex min-w-0 flex-col gap-2">
    <svg
      :viewBox="`0 0 ${WIDTH} ${HEIGHT}`"
      class="h-auto w-full"
      role="img"
      :aria-label="summary"
      focusable="false"
    >
      <line
        v-for="tick in yTicks"
        :key="`y-${tick.y}`"
        :x1="PAD.left"
        :x2="WIDTH - PAD.right"
        :y1="tick.y"
        :y2="tick.y"
        stroke="var(--ix-line-subtle)"
        stroke-width="1"
      />
      <text
        v-for="tick in yTicks"
        :key="`yl-${tick.y}`"
        :x="PAD.left - 6"
        :y="tick.y + 3"
        text-anchor="end"
        class="fill-fg-3 font-mono text-[9px]"
      >{{ tick.label }}</text>

      <line
        :x1="PAD.left"
        :x2="WIDTH - PAD.right"
        :y1="budgetY"
        :y2="budgetY"
        stroke="var(--ix-warn)"
        stroke-width="1"
        stroke-dasharray="4 3"
      />
      <text :x="WIDTH - PAD.right" :y="budgetY - 4" text-anchor="end" class="fill-warn font-mono text-[9px]">
        p95 budget
      </text>

      <path
        v-for="line in lines"
        :key="line.version"
        :d="line.path"
        fill="none"
        :stroke="line.color"
        stroke-width="1.6"
        stroke-linejoin="round"
        stroke-linecap="round"
      />

      <text
        v-for="tick in xTicks"
        :key="`x-${tick.x}`"
        :x="tick.x"
        :y="HEIGHT - 6"
        text-anchor="middle"
        class="fill-fg-3 font-mono text-[9px]"
      >{{ tick.label }}</text>
    </svg>

    <ul class="flex flex-wrap items-center gap-3" aria-label="Latency series">
      <li v-for="line in lines" :key="line.version" class="flex items-center gap-1.5">
        <span class="block h-0.5 w-4 rounded-full" :style="{ background: line.color }" aria-hidden="true" />
        <span class="font-mono text-[0.6875rem] text-fg-2">{{ line.version }}</span>
        <span class="font-mono text-[0.6875rem] text-fg-3">{{ formatSessionLatency(line.last) }}</span>
      </li>
    </ul>
  </div>
</template>
