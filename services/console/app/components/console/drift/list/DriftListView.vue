<script setup lang="ts">
import { computed } from "vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import DriftComparisonChart from "./DriftComparisonChart.vue"
import DriftMetricsTable from "./DriftMetricsTable.vue"
import { driftComparison } from "@/lib/drift-preview"
import { driftComparisonRows } from "@/lib/drift-view"
import { useDriftPreview } from "@/lib/drift-content"
import type { DriftListState } from "@/lib/govern-query"

/**
 * Drift (board 42), platform tier, preview.
 *
 * The board draws the baseline-versus-now chart, the five-metric comparison and
 * the "likely cause" strip. There is no filter bar and no signal inbox on the
 * board, so this page does not draw either; the URL codec stays in the route for
 * the state it already carries.
 */
defineProps<{ state: DriftListState }>()

const preview = useDriftPreview()

const comparison = computed(() => preview.data?.comparison ?? driftComparison)
const comparisonRows = computed(() => driftComparisonRows(comparison.value))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-col gap-1">
      <h1 class="ix-page-title text-fg-1" tabindex="-1" data-page-title>Drift</h1>
      <p class="text-sm text-fg-3">Has behaviour moved away from its baseline?</p>
    </header>

    <IxPanel :title="comparison.metric" :sub="comparison.window" flush>
      <template #actions>
        <span class="flex items-center gap-4 text-xs text-fg-2">
          <span class="inline-flex items-center gap-1.5">
            <span class="size-2 rounded-full bg-fg-off" aria-hidden="true" />
            baseline
          </span>
          <span class="inline-flex items-center gap-1.5">
            <span class="size-2 rounded-full bg-viz-1" aria-hidden="true" />
            now
          </span>
        </span>
      </template>
      <div class="px-4 py-3">
        <DriftComparisonChart :comparison="comparison" />
      </div>
    </IxPanel>

    <div class="grid min-w-0 items-stretch gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <IxPanel title="Metrics against baseline" :sub="`agent: ${comparison.agent.name}`" flush>
        <template #actions>
          <IxPreviewChip />
        </template>
        <DriftMetricsTable :rows="comparisonRows" />
      </IxPanel>

      <IxPanel title="Likely cause" sub="correlation only">
        <IxKv
          :items="comparison.causes.map((cause) => ({ label: cause.label, value: cause.value, mono: true }))"
          label="Likely cause"
        />
      </IxPanel>
    </div>

    <IxNotExposed
      label="Illustrative fixtures"
      reason="no operator route is served for this surface yet"
      source="design only"
    />
  </div>
</template>
