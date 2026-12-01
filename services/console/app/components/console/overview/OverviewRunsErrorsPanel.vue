<script setup lang="ts">
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import RunSeriesChart from "@/components/console/explore/RunSeriesChart.vue"
import type { RunSeries } from "@/lib/run-series"

/**
 * "Runs and errors" (board 11, left panel).
 *
 * The board draws one bar per bucket with the error share stacked on top, the
 * ok/error legend in the header, and nothing under the plot. The series is the
 * proposed timeseries contract, so the panel keeps the one chip that says so;
 * the sentence that used to explain it is gone.
 */
defineProps<{ series: RunSeries; height?: number }>()
</script>

<template>
  <IxPanel title="Runs and errors" :sub="`${series.bucket} buckets · brush to filter Explore`" flush>
    <template #actions>
      <div class="flex items-center gap-4 text-xs text-fg-2">
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-viz-1" aria-hidden="true" />ok</span>
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-crit" aria-hidden="true" />error</span>
      </div>
      <IxChip mono dashed>Proposed contract</IxChip>
    </template>
    <div class="px-4 py-3.5">
      <RunSeriesChart :series="series" label="Runs and errors per bucket" :height="height ?? 250" :legend="false" />
    </div>
  </IxPanel>
</template>
