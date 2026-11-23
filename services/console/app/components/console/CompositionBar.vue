<script setup lang="ts">
import { computed } from "vue"

/**
 * `CompositionBar`: the stacked proportion bar (board 11/44).
 *
 * Extended for v2 in place rather than forked: a segment may name a `tone`, which
 * maps to a palette token, or keep a raw `color` class where a page already owns
 * one. The legend is text with counts, so the bar's encoding is never the only
 * signal.
 */
type CompositionTone = "viz-1" | "viz-2" | "viz-3" | "viz-4" | "viz-5" | "ok" | "warn" | "crit" | "neutral"

type Segment = {
  label: string
  value: number
  color?: string
  tone?: CompositionTone
}

const props = withDefaults(
  defineProps<{
    title: string
    segments: Segment[]
    height?: "sm" | "md"
    showTotal?: boolean
  }>(),
  { height: "sm", showTotal: true },
)

const total = computed(() => props.segments.reduce((sum, segment) => sum + segment.value, 0))
const visible = computed(() => props.segments.filter((segment) => segment.value > 0))

const toneClass: Record<CompositionTone, string> = {
  "viz-1": "bg-viz-1",
  "viz-2": "bg-viz-2",
  "viz-3": "bg-viz-3",
  "viz-4": "bg-viz-4",
  "viz-5": "bg-viz-5",
  ok: "bg-ok",
  warn: "bg-warn",
  crit: "bg-crit",
  neutral: "bg-fg-off",
}

function swatch(segment: Segment): string {
  return segment.tone ? toneClass[segment.tone] : (segment.color ?? "bg-viz-5")
}
</script>

<template>
  <section class="min-w-0">
    <div class="flex items-baseline justify-between gap-2">
      <h3 class="text-2xs font-medium text-fg-3">{{ title }}</h3>
      <span v-if="showTotal" class="font-mono text-2xs text-fg-3 tabular-nums">{{ total.toLocaleString("en-US") }}</span>
    </div>
    <div
      class="mt-2 flex w-full gap-0.5 overflow-hidden rounded-[4px]"
      :class="height === 'sm' ? 'h-2' : 'h-2.5'"
      role="img"
      :aria-label="`${title}: ${visible.map((segment) => `${segment.label} ${segment.value}`).join(', ')}`"
    >
      <span
        v-for="segment in visible"
        :key="segment.label"
        :style="{ width: `${(segment.value / Math.max(total, 1)) * 100}%` }"
        :class="swatch(segment)"
      />
    </div>
    <div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-fg-3">
      <span v-for="segment in segments" :key="segment.label" class="inline-flex items-center gap-1.5">
        <span class="size-1.5 rounded-full" :class="swatch(segment)" aria-hidden="true" />
        {{ segment.label }}
        <span class="font-mono tabular-nums text-fg-2">{{ segment.value.toLocaleString("en-US") }}</span>
      </span>
    </div>
  </section>
</template>
