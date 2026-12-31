<script setup lang="ts">
import IxVerdict from "@/components/console/IxVerdict.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import RunSeriesChart from "@/components/console/explore/RunSeriesChart.vue"
import type { RunSeries } from "@/lib/run-series"

/**
 * "Runs and errors" (board 11, left panel).
 *
 * The board draws one bar per bucket with the error share stacked on top and the
 * ok/error legend in the header. The series is the live
 * `operator.timeseries.read.v1` read, so a failed read renders the panel's
 * refusal and no fixture is substituted.
 */
defineProps<{
  series: RunSeries | null
  pending: boolean
  reason: string | null
  height?: number
}>()
</script>

<template>
  <IxPanel title="Runs and errors" :sub="series ? `${series.bucket} buckets · select a bucket to inspect` : undefined" flush>
    <template #actions>
      <div class="flex items-center gap-4 text-xs text-fg-2">
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-viz-1" aria-hidden="true" />ok</span>
        <span class="flex items-center gap-1.5"><span class="size-[7px] rounded-full bg-crit" aria-hidden="true" />error</span>
      </div>
    </template>
    <div class="px-4 py-3.5">
      <RunSeriesChart
        v-if="series"
        :series="series"
        label="Runs and errors per bucket"
        :height="height ?? 250"
        :legend="false"
        selectable
      />
      <p v-else-if="pending" class="text-xs text-fg-3">Reading the runs series…</p>
      <IxVerdict v-else tone="unavailable" title="Could not read the runs series" :body="reason ?? undefined" />
    </div>
  </IxPanel>
</template>
