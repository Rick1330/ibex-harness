<script setup lang="ts">
import { computed } from "vue"
import { ChevronRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxKv, { type IxKvItem } from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import {
  driftChange,
  driftSuspectedCauses,
  driftSummarySentence,
  formatDriftValue,
  type DriftSignal,
} from "@/lib/drift-preview"
import { driftSignalHref } from "@/lib/govern-query"

/**
 * The selected drift signal, beside the inbox.
 *
 * Every figure is the fixture's. A signal with no suspected cause says so in a
 * sentence instead of rendering an empty list, and the band is shown as its two
 * bounds so "inside/outside" is readable without the chart.
 */
const props = defineProps<{ signal: DriftSignal | null }>()

const causes = computed(() => (props.signal ? driftSuspectedCauses(props.signal) : []))
const rows = computed<IxKvItem[]>(() => {
  if (!props.signal) return []
  return [
    { label: "Baseline", value: formatDriftValue(props.signal.baseline, props.signal.unit), mono: true },
    {
      label: "Band",
      value: `${formatDriftValue(props.signal.baseline - props.signal.tolerance, props.signal.unit)} – ${formatDriftValue(props.signal.baseline + props.signal.tolerance, props.signal.unit)}`,
      mono: true,
    },
    { label: "Observed", value: formatDriftValue(props.signal.observed, props.signal.unit), mono: true },
    { label: "Threshold", value: formatDriftValue(props.signal.threshold, props.signal.unit), mono: true },
    { label: "Owner", value: props.signal.owner ?? "No owner", tone: props.signal.owner ? "default" : "warn" },
    { label: "Monitor", value: props.signal.monitorId, mono: true },
  ]
})
</script>

<template>
  <IxPanel title="Signal" sub="selected row" :heading-level="3">
    <template v-if="signal">
      <div class="flex flex-wrap items-center gap-2">
        <IxBadge :tone="signal.severity === 'critical' ? 'crit' : signal.severity === 'warning' ? 'warn' : 'neutral'">
          {{ signal.severity }}
        </IxBadge>
        <IxBadge :tone="signal.state === 'open' ? 'crit' : signal.state === 'acknowledged' ? 'warn' : 'ok'">
          {{ signal.state }}
        </IxBadge>
        <span class="text-xs text-fg-3">opened {{ formatGovernStamp(signal.openedAt) }}</span>
      </div>

      <p class="mt-3 text-sm leading-5 text-fg-2">{{ driftSummarySentence(signal) }}</p>
      <p class="mt-1 font-mono text-xs text-fg-1">Change {{ driftChange(signal).label }}</p>

      <IxKv class="mt-3" :items="rows" label="Selected drift signal facts" />

      <div class="mt-3">
        <p class="text-xs font-medium text-fg-1">Suspected causes</p>
        <ul v-if="causes.length" class="mt-1.5 divide-y divide-line-subtle rounded-lg border border-line-subtle">
          <li v-for="cause in causes" :key="cause.cause.id" class="px-3 py-2">
            <p class="text-xs font-medium text-fg-1">{{ cause.cause.title }}</p>
            <p class="mt-0.5 text-[0.6875rem] text-fg-3">{{ cause.label }} · {{ formatGovernStamp(cause.cause.at) }}</p>
          </li>
        </ul>
        <p v-else class="mt-1.5 text-xs leading-5 text-fg-3">
          No recorded change in the 72 hours before the first out-of-band point.
        </p>
      </div>

      <NuxtLink
        :to="driftSignalHref(signal.id)"
        class="ix-button-secondary mt-3 inline-flex h-8 items-center gap-1 px-3 text-xs"
      >
        Open signal
        <ChevronRight :size="13" :stroke-width="1.9" aria-hidden="true" />
      </NuxtLink>
    </template>
    <p v-else class="text-xs leading-5 text-fg-3">Select a signal to read its baseline, band and suspected causes.</p>
  </IxPanel>
</template>
