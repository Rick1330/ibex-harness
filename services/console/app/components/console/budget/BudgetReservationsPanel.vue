<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import type { BudgetAgentRow } from "@/lib/budget-content"
import { BUDGET_AMOUNT_CELLS, budgetRowViews, type BudgetRowView } from "@/lib/budget-detail"

/**
 * The Reservations panel (board 43).
 *
 * Renders the five agent scopes with the board's six columns and no footer of its
 * own. The percentage in "Used" is computed from the dollars beside it; the bar is
 * the second signal beside the percentage, never the only one.
 *
 * `Reserved` is the open holds, so it renders the reserved amount through
 * `BUDGET_AMOUNT_CELLS`; the settled spend is a different figure and never appears
 * under that heading.
 */
const props = defineProps<{ rows: BudgetAgentRow[]; loading?: boolean }>()

const views = computed(() => budgetRowViews(props.rows))

const columns = [
  { key: "agent", header: "Agent" },
  { key: "period", header: "Period", width: "8.125rem" },
  { key: "used", header: "Used" },
  { key: "reserved", header: "Reserved", align: "right" as const, mono: true, width: "7.5rem" },
  { key: "limit", header: "Limit", align: "right" as const, mono: true, width: "6.25rem" },
  { key: "state", header: "State", width: "6.25rem" },
]

const rowKey = (row: never): string => (row as BudgetRowView).id

function barWidth(row: BudgetRowView): string {
  return `${Math.min(100, Math.max(0, row.usedPercent))}%`
}

function barTone(row: BudgetRowView): string {
  if (row.state === "over_limit") return "bg-crit"
  if (row.state === "near_limit") return "bg-warn"
  return "bg-viz-1"
}
</script>

<template>
  <IxPanel title="Reservations" :sub="`${rows.length} agents`" flush>
    <template #actions>
      <IxPreviewChip />
    </template>

    <IxDataTable
      :columns="columns"
      :rows="views"
      label="Budget reservations by agent scope, from the labelled preview fixture"
      :row-key="rowKey"
      density="tall"
      :empty-label="loading ? 'Reading reservations…' : 'No reservation matches this view.'"
    >
      <template #cell-agent="{ row }">
        <span class="flex min-w-0 items-center gap-2">
          <span
            class="inline-flex size-5 shrink-0 items-center justify-center rounded-md border border-line-subtle bg-raised font-mono text-[0.625rem] text-fg-2"
            aria-hidden="true"
          >{{ (row as BudgetRowView).initial }}</span>
          <span class="truncate text-[0.8125rem] font-medium text-fg-1">{{ (row as BudgetRowView).agent }}</span>
        </span>
      </template>

      <template #cell-period="{ row }">
        <span class="font-mono text-xs text-fg-2">{{ (row as BudgetRowView).period }}</span>
      </template>

      <template #cell-used="{ row }">
        <span class="flex min-w-0 items-center gap-2">
          <span class="block h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-raised" aria-hidden="true">
            <span class="block h-full rounded-full" :class="barTone(row as BudgetRowView)" :style="{ width: barWidth(row as BudgetRowView) }" />
          </span>
          <span class="shrink-0 font-mono text-xs tabular-nums text-fg-2">{{ (row as BudgetRowView).usedLabel }}</span>
        </span>
      </template>

      <template #cell-reserved="{ row }">
        <span class="font-mono text-xs tabular-nums text-fg-2">{{ BUDGET_AMOUNT_CELLS.reserved(row as BudgetRowView) }}</span>
      </template>

      <template #cell-limit="{ row }">
        <span class="font-mono text-xs tabular-nums text-fg-2">{{ BUDGET_AMOUNT_CELLS.limit(row as BudgetRowView) }}</span>
      </template>

      <template #cell-state="{ row }">
        <IxBadge :tone="(row as BudgetRowView).stateTone">{{ (row as BudgetRowView).stateLabel }}</IxBadge>
      </template>
    </IxDataTable>
  </IxPanel>
</template>
