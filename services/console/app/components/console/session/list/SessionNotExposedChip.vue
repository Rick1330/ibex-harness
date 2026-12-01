<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"

/**
 * A compact `IxNotExposed` for a dense table cell.
 *
 * `IxNotExposed` is a 34px row with a right-aligned contract path — the right
 * shape for a detail panel, the wrong shape inside a 54px table row. This keeps
 * the same vocabulary (dashed border, field name, mono source in the accessible
 * name and the tooltip) at chip size, so a cell can be honest without breaking
 * the row layout.
 */
withDefaults(
  defineProps<{
    /** The field the design shows but the contract does not carry. */
    label: string
    /** Contract path the field would need. */
    source: string
    /** Reader-facing reason, used as the tooltip. */
    reason?: string
  }>(),
  { reason: "not exposed" },
)
</script>

<template>
  <span
    class="inline-flex h-5 max-w-full items-center gap-1 rounded border border-dashed border-line-strong px-1.5 font-mono text-[0.6875rem] leading-none text-fg-3"
    :title="`${label}: ${reason}. Needs ${source}.`"
    :aria-label="`${label}: ${reason}. Needs ${source}.`"
  >
    <CircleDashed :size="11" :stroke-width="1.75" aria-hidden="true" />
    <span class="truncate">{{ label }}</span>
  </span>
</template>
