<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import { formatGovernClock } from "@/lib/govern-format"
import {
  latestErasureJob,
  storeReceiptRows,
  ERASURE_STATUS_LABELS,
  ERASURE_STATUS_TONE,
  type ErasureReceiptRow,
} from "@/lib/evidence-erasure"
import type { OperatorEvidenceDeletions } from "~~/shared/operator/contracts"

/**
 * "Erasure receipts" (board 34): the latest erasure, per store.
 *
 * The store, its receipt state and the time the store confirmed are fields of
 * `operator.evidence.deletions.v1`. The board's *receipt identifier* column is
 * not: the contract reports a store and its state, so the column renders the
 * explicit not-exposed marker and the panel states the field once underneath,
 * rather than a truncated id that would read as a real receipt number.
 */
const props = defineProps<{
  deletions: OperatorEvidenceDeletions | null
  loading: boolean
}>()

/**
 * The only action this panel offers: widen the window so an older erasure is
 * readable. The page owns the range, so the panel asks rather than deciding.
 */
defineEmits<{ widen: [] }>()

const job = computed(() => latestErasureJob(props.deletions))
const rows = computed(() => storeReceiptRows(job.value))

const columns: IxTableColumn<never>[] = [
  { key: "store", header: "Store", width: "9rem" },
  { key: "receipt", header: "Receipt" },
  { key: "state", header: "State", width: "8rem" },
  { key: "at", header: "At", width: "6rem", mono: true },
]

const jobTone = computed(() => (job.value ? ERASURE_STATUS_TONE[job.value.status] : "neutral"))
const jobLabel = computed(() => (job.value ? ERASURE_STATUS_LABELS[job.value.status] : null))
const jobId = computed(() => (job.value ? `${job.value.id.slice(0, 8)}…` : null))
</script>

<template>
  <IxPanel title="Erasure receipts" sub="latest erasure in the window · one row per store" flush>
    <template v-if="jobLabel" #actions>
      <IxChip mono>{{ jobId }}</IxChip>
      <IxBadge :tone="jobTone === 'ok' ? 'ok' : jobTone === 'crit' ? 'crit' : 'warn'">{{ jobLabel }}</IxBadge>
    </template>

    <EvidenceSkeleton v-if="loading" :rows="4" label="Reading the erasure receipts" class="px-4" />
    <IxDataTable
      v-else-if="rows.length"
      :columns="columns"
      :rows="rows"
      label="Erasure receipts by store"
      :row-key="(row) => (row as { store: string }).store"
      density="default"
    >
      <template #cell-store="{ row }">
        <span class="text-fg-2">{{ (row as ErasureReceiptRow).store }}</span>
      </template>
      <template #cell-receipt>
        <IxChip dashed mono title="The deletion contract reports a store and its state, not a receipt identifier">
          not exposed
        </IxChip>
      </template>
      <template #cell-state="{ row }">
        <IxBadge :tone="(row as ErasureReceiptRow).stateTone">{{ (row as ErasureReceiptRow).state }}</IxBadge>
      </template>
      <template #cell-at="{ row }">
        <span class="whitespace-nowrap">{{ formatGovernClock((row as ErasureReceiptRow).at) }}</span>
      </template>
    </IxDataTable>
    <div v-else-if="deletions" class="p-4">
      <GovernEmptyState
        title="No erasure in this window"
        reason="The deletion contract returned no erasure job for the selected range."
        next-step="Widen the range to include older erasure requests."
        action-label="Widen to 30 days"
        @action="$emit('widen')"
      />
    </div>
    <p v-else class="p-4 text-sm text-fg-3">
      The deletion record was not read, so no receipt is shown.
    </p>

    <div v-if="rows.length" class="px-4 pb-3">
      <IxNotExposed
        label="Per-store receipt id"
        reason="the contract reports a store and its state, not a receipt identifier"
        source="operator.evidence.deletions.v1"
      />
      <p class="mt-2 text-[0.6875rem] leading-4 text-fg-3">
        A receipt is the store's own answer: <span class="font-mono">verified absent</span> means that store reported the
        subject absent. A failed store keeps the receipt open; it is not retried silently.
      </p>
    </div>
  </IxPanel>
</template>
