<script setup lang="ts">
import IxBadge from "@/components/ix/IxBadge.vue"
import { driftComparisonTone, type DriftComparisonRow } from "@/lib/drift-view"

/**
 * Board 42's "Metrics against baseline" table.
 *
 * Five rows, values exactly as the fixture records them. The change column is the
 * fixture's own label (it carries its own sign and unit), and State is a word with
 * a tone, never a bare colour.
 */
defineProps<{ rows: DriftComparisonRow[] }>()
</script>

<template>
  <div class="ix-scroll min-w-0 overflow-x-auto" role="region" aria-label="Scrollable table" tabindex="0">
    <table class="w-full min-w-[40rem] border-collapse text-[0.84375rem]" aria-label="Metrics against baseline">
      <caption class="sr-only">
        Each metric's certified 30-day baseline, the current week, the change, and whether the metric is drifting.
      </caption>
      <thead>
        <tr class="border-b border-line">
          <th scope="col" class="h-8 px-3 text-left text-xs font-medium text-fg-3">Metric</th>
          <th scope="col" class="h-8 w-[8.5rem] px-3 text-right text-xs font-medium text-fg-3">Baseline (30 d)</th>
          <th scope="col" class="h-8 w-[7.5rem] px-3 text-right text-xs font-medium text-fg-3">This week</th>
          <th scope="col" class="h-8 w-[6.5rem] px-3 text-right text-xs font-medium text-fg-3">Change</th>
          <th scope="col" class="h-8 w-[7.5rem] px-3 text-left text-xs font-medium text-fg-3">State</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.metric"
          class="border-b border-line-subtle last:border-b-0"
          :aria-label="`${row.metric}: ${row.stateLabel}`"
        >
          <td class="px-3 py-2 text-[0.8125rem] font-medium text-fg-1">{{ row.metric }}</td>
          <td class="px-3 py-2 text-right font-mono text-xs text-fg-2 tabular-nums">{{ row.baseline }}</td>
          <td class="px-3 py-2 text-right font-mono text-xs text-fg-1 tabular-nums">{{ row.observed }}</td>
          <td class="px-3 py-2 text-right font-mono text-xs text-fg-2 tabular-nums">{{ row.changeLabel }}</td>
          <td class="px-3 py-2">
            <IxBadge :tone="driftComparisonTone(row.state)">{{ row.stateLabel }}</IxBadge>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
