<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"

/**
 * A compact `IxNotExposed` for a dense table cell or a KPI slot.
 *
 * `IxNotExposed` is a 34px dashed row with a right-aligned contract path — the
 * right shape for a panel, the wrong shape inside a 36px table row or beside a
 * 24px figure. This keeps the vocabulary (dashed border, field name, mono source
 * in the accessible name and the tooltip) at chip size, so a cell stays honest
 * without breaking the row layout. The reason and the `src` travel in the
 * accessible name, so the contract is reachable by keyboard and screen reader.
 */
withDefaults(
  defineProps<{
    /** The field the design shows but no contract carries. */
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
