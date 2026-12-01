<script setup lang="ts">
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import { PLATFORM_GAPS } from "@/lib/platform-view"

/**
 * Signals the board draws and the health contract does not carry.
 *
 * One dashed row per gap: the signal, what the snapshot cannot answer, and the
 * contract that would. The per-dependency gaps stay in the dependency table and
 * the capacity gap beside the recovery readout, so no absence is shown twice.
 */
defineProps<{ resolved: boolean }>()

const SHOWN_ELSEWHERE = new Set(["Capacity and saturation", "Per-dependency latency", "Per-dependency role"])
const gaps = PLATFORM_GAPS.filter((gap) => !SHOWN_ELSEWHERE.has(gap.label))
</script>

<template>
  <div class="flex flex-col gap-2">
    <IxNotExposed
      v-for="gap in gaps"
      :key="gap.label"
      :label="gap.label"
      :reason="resolved ? gap.reason : `${gap.reason}; no snapshot read`"
      :source="gap.source"
    />
  </div>
</template>
