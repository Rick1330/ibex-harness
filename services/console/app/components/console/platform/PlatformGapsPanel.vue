<script setup lang="ts">
import { CircleSlash } from "@lucide/vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { PLATFORM_GAPS } from "@/lib/platform-view"

/**
 * Signals the board draws and the health contract does not carry.
 *
 * Each row names the signal, why the snapshot cannot answer it, and the contract
 * that would. These are the only "missing" markers the page renders, so the
 * reader meets each gap once instead of a dashed cell in every panel. The
 * per-dependency gaps stay beside the dependency table where they belong.
 */
defineProps<{ resolved: boolean }>()

/**
 * Signals already named beside the panel that owns their context. The queue
 * panel carries capacity and saturation; the dependency table carries the two
 * per-dependency gaps. Repeating them here would show one absence twice.
 */
const SHOWN_ELSEWHERE = new Set(["Capacity and saturation", "Per-dependency latency", "Per-dependency role"])
const gaps = PLATFORM_GAPS.filter((gap) => !SHOWN_ELSEWHERE.has(gap.label))
</script>

<template>
  <IxPanel title="Not connected" sub="no contract serves these signals">
    <template #icon>
      <CircleSlash :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
    </template>

    <div class="flex flex-col gap-2">
      <IxNotExposed
        v-for="gap in gaps"
        :key="gap.label"
        :label="gap.label"
        :reason="resolved ? gap.reason : `${gap.reason}; no snapshot resolved on this visit`"
        :source="gap.source"
      />
    </div>
    <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
      A gap closes when its contract is registered; the page then reads it instead of this row. Until then the page
      shows nothing where the design shows a figure, which is the honest state.
    </p>
  </IxPanel>
</template>
