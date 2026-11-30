<script setup lang="ts">
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import type { PlatformSignal, PlatformSignalTone } from "@/lib/platform-view"

/**
 * One figure in the Platform strip (board 38 `.kpi`).
 *
 * `IxKpi` cannot carry the two lines this page owes the reader — the contract
 * field the figure came from and the snapshot's freshness — so this tile keeps
 * the same geometry and adds them as mono provenance. Nothing is inferred: a
 * null field arrives as the `Not reported` value and no tone.
 */
defineProps<{ signal: PlatformSignal; contract: string }>()

const VALUE_TONE: Record<PlatformSignalTone, string> = {
  default: "text-fg-1",
  warning: "text-warn",
  critical: "text-crit",
  success: "text-ok",
  muted: "text-fg-3",
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-1 border-r border-line-subtle px-4 py-3 last:border-r-0 max-md:border-r-0">
    <p class="text-[0.78125rem] leading-4 text-fg-3">{{ signal.label }}</p>
    <p class="text-2xl leading-[1.875rem] font-medium tracking-[-0.025em] tabular-nums" :class="VALUE_TONE[signal.tone]">
      {{ signal.value }}<span v-if="signal.unit" class="ml-0.5 text-xs font-normal tracking-normal text-fg-3">{{ signal.unit }}</span>
    </p>
    <p class="text-xs leading-4 text-fg-3">{{ signal.helper }}</p>
    <p class="mt-auto flex flex-col gap-0.5 pt-1">
      <IxSourceLabel :source="contract" />
      <span class="font-mono text-[0.625rem] leading-4 break-words text-fg-3">
        {{ signal.field }} · {{ signal.freshness }}
      </span>
    </p>
  </div>
</template>
