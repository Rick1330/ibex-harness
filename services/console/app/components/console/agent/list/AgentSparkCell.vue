<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"
import IxSpark from "@/components/ix/IxSpark.vue"

/**
 * One list cell of the v2 Agents table: a 70×20 sparkline above the counter.
 *
 * The sparkline is a proposed 24-hour series. When the proposed contract does not
 * model this agent, the cell renders a dashed marker naming the contract instead
 * of drawing a line from another agent's numbers.
 */
withDefaults(
  defineProps<{
    values: number[] | null
    label: string
    value: string
    tone?: "neutral" | "accent" | "ok" | "warn" | "crit" | "memory"
    /** Contract the proposed series would need. */
    source?: string
  }>(),
  { tone: "neutral", source: "agent.activity.v1" },
)
</script>

<template>
  <span class="flex min-w-0 flex-col gap-1">
    <IxSpark v-if="values && values.length > 0" :values="values" :label="label" :tone="tone" :width="70" :height="20" />
    <span
      v-else
      class="inline-flex h-5 w-[70px] items-center gap-1 rounded border border-dashed border-line-strong px-1.5 font-mono text-[0.625rem] leading-none whitespace-nowrap text-fg-3"
      :title="`${label}: not exposed. Needs ${source}.`"
      :aria-label="`${label}: not exposed. Needs ${source}.`"
    >
      <CircleDashed :size="10" :stroke-width="1.75" aria-hidden="true" />
      no series
    </span>
    <span class="font-mono text-xs tabular-nums text-fg-2">{{ value }}</span>
  </span>
</template>
