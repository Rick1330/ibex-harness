<script setup lang="ts">
import { computed } from "vue"
import IxHisto from "@/components/ix/IxHisto.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { formatDuration } from "@/lib/format"
import { formatGovernNumber } from "@/lib/govern-format"
import { RUN_SERIES_CONTRACT } from "@/lib/run-series"
import type { OverviewLatency } from "@/lib/overview-view"

/**
 * "Latency" (board 11, middle panel).
 *
 * The design plots p50 and p95 over the window. No served route reports either
 * series, so the panel shows what the page can prove — the nearest-rank p50/p95
 * and the shape of the durations it read — and names the contract a window series
 * would need instead of drawing one.
 */
const props = defineProps<{ latency: OverviewLatency }>()

const edges = computed(() => {
  const maximum = props.latency.maximum
  if (maximum === null) return []
  return [0, Math.round(maximum / 2), Math.round(maximum)]
})
</script>

<template>
  <IxPanel title="Latency" sub="p50 and p95 of the rows read" flush>
    <template #actions>
      <IxSourceLabel source="operator.trace-list.v1" />
    </template>
    <div class="flex flex-col gap-3 px-4 py-3">
      <dl class="flex items-end gap-6">
        <div>
          <dt class="text-[0.78125rem] text-fg-3">p50</dt>
          <dd class="font-mono text-xl leading-7 text-fg-1">
            {{ latency.p50 === null ? "Not reported" : formatDuration(latency.p50) }}
          </dd>
        </div>
        <div>
          <dt class="text-[0.78125rem] text-fg-3">p95</dt>
          <dd class="font-mono text-xl leading-7 text-fg-1">
            {{ latency.p95 === null ? "Not reported" : formatDuration(latency.p95) }}
          </dd>
        </div>
        <div class="ml-auto text-right">
          <dt class="text-[0.78125rem] text-fg-3">Durations read</dt>
          <dd class="font-mono text-sm text-fg-2">{{ formatGovernNumber(latency.count) }}</dd>
        </div>
      </dl>

      <div v-if="latency.count > 0" class="flex flex-col gap-1">
        <IxHisto
          :bars="latency.counts"
          :label="`Reported run durations in ${latency.counts.length} equal bins up to ${formatDuration(latency.maximum)}`"
          :height="96"
        />
        <div class="flex justify-between font-mono text-[0.625rem] text-fg-3" aria-hidden="true">
          <span v-for="(edge, index) in edges" :key="`${index}-${edge}`">{{ formatDuration(edge) }}</span>
        </div>
      </div>
      <p v-else class="text-xs leading-5 text-fg-3">
        No run on this page reported a duration, so no distribution is drawn. A run with no endpoint is not a zero-millisecond
        run.
      </p>

      <IxNotExposed
        label="p50 and p95 over time"
        reason="no served latency series; the figures above describe the rows this page read"
        :source="RUN_SERIES_CONTRACT"
      />
    </div>
  </IxPanel>
</template>
