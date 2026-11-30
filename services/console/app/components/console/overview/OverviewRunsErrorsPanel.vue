<script setup lang="ts">
import IxChip from "@/components/ix/IxChip.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import RunSeriesChart from "@/components/console/explore/RunSeriesChart.vue"
import { RUN_SERIES_CONTRACT, type RunSeries } from "@/lib/run-series"

/**
 * "Runs and errors" (board 11, left panel).
 *
 * The chart is the proposed timeseries contract: no served route reports runs
 * per bucket, so the panel says so in the header and names the contract the real
 * aggregate would come from. Nothing here is read as live.
 */
defineProps<{ series: RunSeries; height?: number }>()
</script>

<template>
  <IxPanel title="Runs and errors" :sub="`${series.bucket} buckets · proposed series`" flush>
    <template #actions>
      <IxChip mono dashed>Proposed contract</IxChip>
    </template>
    <div class="flex flex-col gap-3 px-4 py-3">
      <RunSeriesChart :series="series" label="Runs and errors per bucket" :height="height ?? 200" />
      <IxNotExposed
        label="Window run and error counts"
        reason="the chart renders the proposed series; no served aggregate exists"
        :source="RUN_SERIES_CONTRACT"
      />
    </div>
  </IxPanel>
</template>
