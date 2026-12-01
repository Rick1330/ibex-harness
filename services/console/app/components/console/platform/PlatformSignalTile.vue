<script setup lang="ts">
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import type { PlatformSignal, PlatformSignalTone } from "@/lib/platform-view"

/**
 * One figure in the Platform strip (board 38 `.kpi`).
 *
 * The board's geometry: label 12.5/16 in `fg-3`, value 24/30 tabular, and the
 * board's delta line in mono. The tile adds only the contract `src` line, so the
 * figure keeps its provenance without a paragraph under it.
 */
defineProps<{ signal: PlatformSignal; contract: string }>()

const VALUE_TONE: Record<PlatformSignalTone, string> = {
  default: "text-fg-1",
  warning: "text-warn",
  critical: "text-crit",
  success: "text-ok",
  muted: "text-fg-3",
}

const DELTA_TONE: Record<PlatformSignal["deltaTone"], string> = {
  default: "text-fg-3",
  ok: "text-ok",
  warn: "text-warn",
  crit: "text-crit",
  muted: "text-fg-3",
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-0.5 px-4 py-3">
    <p class="text-[0.78125rem] leading-4 text-fg-3">{{ signal.label }}</p>
    <div class="flex min-w-0 items-end justify-between gap-2">
      <p class="text-2xl leading-[1.875rem] font-medium tracking-[-0.025em] tabular-nums" :class="VALUE_TONE[signal.tone]">
        {{ signal.value }}
      </p>
      <span v-if="signal.delta" class="font-mono text-xs leading-none tabular-nums" :class="DELTA_TONE[signal.deltaTone]">
        {{ signal.delta }}
      </span>
    </div>
    <IxSourceLabel class="mt-1" :source="contract" />
  </div>
</template>
