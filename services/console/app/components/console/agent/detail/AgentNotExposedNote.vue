<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"

/**
 * A compact, stacked "not exposed" note for a 270px facet panel.
 *
 * `IxNotExposed` lays the field, reason and contract path on one 34px row, which
 * is right under a table and unreadable in the narrow filter column. This keeps
 * the same vocabulary — dashed edge, field name, reason, mono source — stacked,
 * and carries the full sentence as the accessible name.
 */
withDefaults(
  defineProps<{
    label: string
    source: string
    reason?: string
  }>(),
  { reason: "not exposed" },
)
</script>

<template>
  <div
    class="flex flex-col gap-0.5 rounded-md border border-dashed border-line-strong px-2 py-1.5"
    role="note"
    :aria-label="`${label}: ${reason}. Needs ${source}.`"
  >
    <span class="flex items-center gap-1.5 text-[0.75rem] leading-4 font-medium text-fg-2">
      <CircleDashed :size="11" :stroke-width="1.75" class="shrink-0 text-fg-3" aria-hidden="true" />
      {{ label }}
    </span>
    <span class="text-[0.625rem] leading-4 text-fg-3">{{ reason }}</span>
    <span class="truncate font-mono text-[0.625rem] leading-4 text-fg-3" :title="source">{{ source }}</span>
  </div>
</template>
