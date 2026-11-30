<script setup lang="ts">
import { computed } from "vue"
import { ChevronRight } from "@lucide/vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { deliveryChain } from "@/lib/evidence-view"
import type { OperatorEvidenceSummary, PlatformHealth } from "~~/shared/operator/contracts"

/**
 * "Delivery chain" (board 34): where a run can get stuck.
 *
 * The four stage counts come from `operator.evidence.summary.v1`'s delivery
 * counts, folded into the stage that owns them. The three rows under the chain
 * are the board's operator questions; only the outbox sequence is served (by
 * `operator.platform.health.v1`), so the other two render as explicit
 * not-exposed rows rather than a description of a state nobody read.
 */
const props = defineProps<{
  summary: OperatorEvidenceSummary | null
  health: PlatformHealth | null
  loading: boolean
}>()

const nodes = computed(() => (props.summary ? deliveryChain(props.summary) : []))

const outboxSeq = computed(() => props.health?.outbox_max_aggregate_seq ?? null)

const chainRows = computed(() =>
  outboxSeq.value === null
    ? []
    : [{ label: "Outbox sequence", value: formatGovernNumber(outboxSeq.value), mono: true }],
)
</script>

<template>
  <IxPanel title="Delivery chain" sub="where a run can get stuck">
    <EvidenceSkeleton v-if="loading" :rows="4" height="3.25rem" label="Reading the delivery counts" />
    <div v-else-if="nodes.length" class="flex flex-col gap-3">
      <ol class="flex flex-wrap items-stretch gap-2" aria-label="Delivery stages">
        <template v-for="(node, index) in nodes" :key="node.id">
          <li class="min-w-0 flex-1">
            <div class="flex h-full flex-col gap-1.5 rounded-lg border border-line bg-raised px-3.5 py-3">
              <div class="flex items-center justify-between gap-2">
                <b class="text-sm font-medium text-fg-1">{{ node.label }}</b>
                <span class="ix-chain-dot" :data-tone="node.tone" :aria-label="node.tone" role="img" />
              </div>
              <span class="font-mono text-xl tabular-nums text-fg-1">{{ node.value }}</span>
              <span class="text-xs leading-4 text-fg-3">{{ node.detail }}</span>
            </div>
          </li>
          <li
            v-if="index < nodes.length - 1"
            class="flex items-center text-fg-3"
            aria-hidden="true"
          >
            <ChevronRight :size="18" :stroke-width="1.6" />
          </li>
        </template>
      </ol>

      <div>
        <IxKv :items="chainRows" label="Delivery chain state" />
        <IxSourceLabel
          v-if="chainRows.length"
          source="operator.platform.health.v1"
          class="mt-1"
        />
        <div v-else class="mt-2">
          <IxNotExposed
            label="Outbox sequence"
            reason="the platform health read did not return a snapshot on this visit"
            source="operator.platform.health.v1"
          />
        </div>
        <div class="mt-2 flex flex-col gap-2">
          <IxNotExposed
            label="Relay state"
            reason="the summary reports delivery counts, not the relay's process state"
            source="operator.evidence.relay.v1"
          />
          <IxNotExposed
            label="Fence check"
            reason="the tombstone fence is checked by the relay, not reported by a contract"
            source="operator.evidence.fence.v1"
          />
        </div>
      </div>
    </div>
    <p v-else class="py-6 text-sm text-fg-3">
      The delivery counts were not read, so no stage is drawn.
    </p>
  </IxPanel>
</template>

<style scoped>
.ix-chain-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--ix-fg-off);
}

.ix-chain-dot[data-tone="ok"] {
  background: var(--ix-ok);
}

.ix-chain-dot[data-tone="warn"] {
  background: var(--ix-warn);
}

.ix-chain-dot[data-tone="crit"] {
  background: var(--ix-crit);
}
</style>
