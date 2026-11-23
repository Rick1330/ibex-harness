<script setup lang="ts">
import { computed } from "vue"

/**
 * `IxSpark`: inline sparkline (board 02 KPI sparkline, spec §10 charts).
 *
 * A chart is not decoration: the SVG carries a text alternative naming what is
 * plotted and the range, and the path is derived from the values only. Animation
 * is absent, so `prefers-reduced-motion` needs no special case.
 */
const props = withDefaults(
  defineProps<{
    values: number[]
    /** Required text summary; the chart has no other accessible name. */
    label: string
    width?: number
    height?: number
    tone?: "neutral" | "accent" | "ok" | "warn" | "crit" | "memory"
    fill?: boolean
  }>(),
  { width: 70, height: 20, tone: "neutral", fill: true },
)

const geometry = computed(() => {
  const values = props.values.filter((value) => Number.isFinite(value))
  if (values.length === 0) return null
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const step = values.length > 1 ? props.width / (values.length - 1) : 0
  const points = values.map((value, index) => {
    const x = Number((index * step).toFixed(2))
    const y = Number((props.height - ((value - min) / span) * (props.height - 2) - 1).toFixed(2))
    return { x, y }
  })
  const line = points.map((point) => `${point.x},${point.y}`).join(" L")
  const area = `M0,${props.height} L${line} L${props.width},${props.height} Z`
  return { line: `M${line}`, area, min, max }
})
</script>

<template>
  <svg
    v-if="geometry"
    class="ix-spark"
    :width="width"
    :height="height"
    :viewBox="`0 0 ${width} ${height}`"
    role="img"
    :aria-label="label"
    :data-tone="tone"
    focusable="false"
  >
    <path v-if="fill" class="ix-spark-area" :d="geometry.area" />
    <path class="ix-spark-line" :d="geometry.line" />
  </svg>
  <span v-else class="ix-spark-empty" :style="{ width: `${width}px`, height: `${height}px` }" :aria-label="label" role="img" />
</template>

<style scoped>
.ix-spark {
  display: block;
  color: var(--ix-fg-3);
}

.ix-spark[data-tone="accent"] {
  color: var(--ix-accent);
}

.ix-spark[data-tone="ok"] {
  color: var(--ix-ok);
}

.ix-spark[data-tone="warn"] {
  color: var(--ix-warn);
}

.ix-spark[data-tone="crit"] {
  color: var(--ix-crit);
}

.ix-spark[data-tone="memory"] {
  color: var(--ix-memory);
}

.ix-spark-line {
  fill: none;
  stroke: currentColor;
  stroke-width: 1.4;
  stroke-linejoin: round;
  stroke-linecap: round;
}

.ix-spark-area {
  fill: currentColor;
  opacity: 0.12;
  stroke: none;
}

.ix-spark-empty {
  display: block;
  border-bottom: 1px dashed var(--ix-line-strong);
}
</style>
