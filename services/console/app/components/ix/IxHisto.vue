<script setup lang="ts">
import { computed } from "vue"

/**
 * `IxHisto`: a small bar histogram (board 14 "sessions over time", board 44).
 *
 * Bars are drawn from counts only; the accessible name states the bucket count,
 * the total and the peak, so the shape is available as text. `highlight` marks
 * the selected bucket (the chart brush sets the same range).
 */
const props = withDefaults(
  defineProps<{
    bars: number[]
    /** Required text summary of what the bars are. */
    label: string
    height?: number
    tone?: "accent" | "neutral" | "memory"
    highlight?: number
  }>(),
  { height: 36, tone: "accent", highlight: undefined },
)

const peak = computed(() => Math.max(1, ...props.bars))
const total = computed(() => props.bars.reduce((sum, value) => sum + value, 0))
const summary = computed(
  () => `${props.label}: ${props.bars.length} buckets, ${total.value} total, peak ${peak.value}.`,
)

const toneVar = computed(() => {
  if (props.tone === "neutral") return "var(--ix-fg-3)"
  if (props.tone === "memory") return "var(--ix-memory)"
  return "var(--ix-viz-1)"
})
</script>

<template>
  <div class="ix-histo" role="img" :aria-label="summary" :style="{ height: `${height}px`, '--ix-histo-tone': toneVar }">
    <span
      v-for="(bar, index) in bars"
      :key="index"
      class="ix-histo-bar"
      :data-highlight="highlight === index ? 'true' : undefined"
      :style="{ height: `${Math.max(4, (bar / peak) * 100)}%` }"
      aria-hidden="true"
    />
  </div>
</template>

<style scoped>
.ix-histo {
  display: flex;
  min-width: 0;
  align-items: flex-end;
  gap: 2px;
}

.ix-histo-bar {
  flex: 1 1 0;
  min-width: 1px;
  border-radius: 2px 2px 0 0;
  background: color-mix(in srgb, var(--ix-histo-tone) 55%, transparent);
}

.ix-histo-bar[data-highlight="true"] {
  background: var(--ix-histo-tone);
}
</style>
