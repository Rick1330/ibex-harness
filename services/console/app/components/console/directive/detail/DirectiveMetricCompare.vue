<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import DirectiveNotExposedChip from "../DirectiveNotExposedChip.vue"

/**
 * "Metric compare" (board 32, right column).
 *
 * Every row the board draws — error rate, p95 latency, escalations — is a
 * per-version outcome metric, and no contract serves one. The panel keeps the
 * board's rows and puts the dashed marker where the value would be, with the
 * source each would need, rather than a dash or a plausible number. The outcome
 * deltas are the proposed `agent.activity.v1` shape, not this contract's.
 */
defineProps<{ fromLabel: string; toLabel: string }>()

const rows = computed(() => [
  { label: "Error rate", source: "operator.directives.version-metrics" },
  { label: "p95 latency", source: "operator.directives.version-metrics" },
  { label: "Escalations", source: "operator.directives.outcomes" },
])
</script>

<template>
  <IxPanel title="Metric compare" :sub="`${fromLabel} vs ${toLabel}`">
    <dl class="flex flex-col">
      <div
        v-for="row in rows"
        :key="row.label"
        class="flex h-8 items-center justify-between gap-3 border-b border-line-subtle last:border-b-0"
      >
        <dt class="text-[0.84375rem] text-fg-3">{{ row.label }}</dt>
        <dd>
          <DirectiveNotExposedChip label="no metric" reason="per-version outcomes are not served" :source="row.source" />
        </dd>
      </div>
    </dl>
    <p class="mt-2 border-t border-line-subtle pt-2 text-[0.6875rem] leading-4 text-fg-3">
      A measured change needs both versions' outcomes on live traffic. The proposed
      <code class="font-mono">agent.activity.v1</code> contract models the comparison; no route serves it.
    </p>
    <p class="mt-1">
      <IxSourceLabel source="v2-contracts · outcome compare" />
    </p>
  </IxPanel>
</template>
