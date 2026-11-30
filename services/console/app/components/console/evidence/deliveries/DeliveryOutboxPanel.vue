<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable, { type IxRowTone, type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { formatGovernClock } from "@/lib/govern-format"
import type { DeliveryRow } from "@/lib/evidence-deliveries"

/**
 * Board 35's outbox table.
 *
 * Columns are the board's; the first is the row's state, which carries both a
 * colour and a word so colour is never the only signal. The table is a grid: `j`
 * / `k` move, `Enter` opens the detail on the right, `Esc` clears the selection.
 */
const props = defineProps<{
  rows: DeliveryRow[]
  loading: boolean
  selectedId: string | null
  filterLabel: string
}>()

const emit = defineEmits<{
  select: [row: DeliveryRow]
  "clear-filters": []
}>()

const columns: IxTableColumn<never>[] = [
  { key: "run", header: "Run", width: "7rem", mono: true },
  { key: "state", header: "State", width: "7.5rem" },
  { key: "destination", header: "Destination", width: "10rem", mono: true },
  { key: "attempts", header: "Attempts", width: "5rem", align: "right" },
  { key: "lastError", header: "Last error" },
  { key: "when", header: "When", width: "5rem", mono: true },
]

const badgeTone = (row: DeliveryRow): "ok" | "warn" | "crit" | "neutral" =>
  row.tone === "ok" ? "ok" : row.tone === "warn" ? "warn" : row.tone === "crit" ? "crit" : "neutral"

const rowTone = (row: never): IxRowTone | undefined => {
  const tone = (row as DeliveryRow).tone
  return tone === "ok" ? "ok" : tone === "warn" ? "warn" : tone === "crit" ? "crit" : undefined
}

const filtered = computed(() => props.filterLabel !== "Needs action" && props.filterLabel !== "Everything")

function onSelectKey(key: string | null): void {
  const row = props.rows.find((entry) => entry.id === key)
  if (row) emit("select", row)
}
</script>

<template>
  <div class="min-w-0">
    <EvidenceSkeleton v-if="loading" :rows="8" height="2.75rem" label="Reading the per-delivery rows" class="px-4 py-3" />
    <IxDataTable
      v-else-if="rows.length"
      :columns="columns"
      :rows="rows"
      label="Outbox deliveries"
      :row-key="(row) => (row as DeliveryRow).id"
      selectable
      :selected-key="selectedId"
      :row-tone="rowTone"
      empty-label="No delivery row"
      @update:selected-key="onSelectKey"
      @open="(row) => emit('select', row as DeliveryRow)"
    >
      <template #cell-run="{ row }">
        <button
          type="button"
          class="font-mono text-fg-1 underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          :aria-label="`Open delivery ${(row as DeliveryRow).runId}`"
          @click="emit('select', row as DeliveryRow)"
        >
          {{ (row as DeliveryRow).runId }}
        </button>
      </template>
      <template #cell-state="{ row }">
        <IxBadge :tone="badgeTone(row as DeliveryRow)">{{ (row as DeliveryRow).stateLabel }}</IxBadge>
      </template>
      <template #cell-attempts="{ row }">
        <span class="tabular-nums">{{ (row as DeliveryRow).attemptCount }}</span>
      </template>
      <template #cell-lastError="{ row }">
        <span class="block truncate text-fg-2">
          {{ (row as DeliveryRow).lastError ?? "no error recorded" }}
        </span>
      </template>
      <template #cell-when="{ row }">
        <span class="whitespace-nowrap text-fg-3">{{ formatGovernClock((row as DeliveryRow).lastAttemptAt) }}</span>
      </template>
    </IxDataTable>
    <div v-else class="p-4">
      <GovernEmptyState
        v-if="filtered"
        title="0 deliveries match"
        :reason="`No proposed row is in the ${filterLabel.toLowerCase()} state within the filtered set.`"
        next-step="Clear the filter to see every proposed row, or widen the window in the evidence summary."
        action-label="Clear the state filter"
        @action="emit('clear-filters')"
      />
      <GovernEmptyState
        v-else
        title="No delivery row in this range"
        reason="The proposed contract returned no row for the selected window. A summary count without a row is not expanded into one."
        next-step="Widen the range on the Evidence page, or check Data coverage if you expected traffic."
      />
    </div>
  </div>
</template>
