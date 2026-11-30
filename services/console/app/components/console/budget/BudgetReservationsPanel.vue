<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import type { BudgetAgentRow } from "@/lib/budget-content"
import {
  budgetRowViews,
  BUDGET_STATE_TONES,
  type BudgetRowView,
} from "@/lib/budget-detail"

/**
 * The Reservations panel (board 43).
 *
 * Renders the five agent scopes with the board's six columns. The percentage in
 * "Used" is computed from the committed and held dollars beside it, so the row
 * cannot show a share that its own figures contradict. State carries a word and a
 * tone; the tinted bar is a second signal, never the only one.
 */
const props = defineProps<{ rows: BudgetAgentRow[]; loading?: boolean }>()

const views = computed(() => budgetRowViews(props.rows))

const columns = [
  { key: "agent", header: "Agent" },
  { key: "period", header: "Period", width: "8rem" },
  { key: "used", header: "Used", width: "11rem" },
  { key: "reserved", header: "Reserved", align: "right" as const, mono: true, width: "8rem" },
  { key: "limit", header: "Limit", align: "right" as const, mono: true, width: "8rem" },
  { key: "state", header: "State", width: "8rem" },
]

const rowKey = (row: never): string => (row as BudgetRowView).id
const rowTone = (row: never): "ok" | "warn" | "crit" | undefined =>
  BUDGET_STATE_TONES[(row as BudgetRowView).state]

function barWidth(row: BudgetRowView): string {
  return `${Math.min(100, Math.max(0, row.usedPercent))}%`
}

function barTone(row: BudgetRowView): string {
  if (row.state === "over_limit") return "bg-crit"
  if (row.state === "near_limit") return "bg-warn"
  return "bg-ok"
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
      :row-tone="rowTone"
      density="tall"
      :empty-label="loading ? 'Reading reservations…' : 'No reservation matches this view.'"
    >
      <template #cell-agent="{ row }">
        <span class="flex min-w-0 items-center gap-2">
          <span
            class="inline-flex size-6 shrink-0 items-center justify-center rounded-full border border-line-subtle bg-raised font-mono text-[0.6875rem] text-fg-2"
            aria-hidden="true"
          >{{ (row as BudgetRowView).initial }}</span>
          <span class="truncate text-sm font-medium text-fg-1">{{ (row as BudgetRowView).agent }}</span>
        </span>
      </template>

      <template #cell-period="{ row }">
        <span class="font-mono text-xs text-fg-2">{{ (row as BudgetRowView).period }}</span>
      </template>

      <template #cell-used="{ row }">
        <span class="flex w-28 min-w-0 flex-col gap-1">
          <span class="font-mono text-xs tabular-nums text-fg-1">{{ (row as BudgetRowView).usedLabel }}</span>
          <span class="block h-1 w-full overflow-hidden rounded-full bg-raised" aria-hidden="true">
            <span class="block h-1 rounded-full" :class="barTone(row as BudgetRowView)" :style="{ width: barWidth(row as BudgetRowView) }" />
          </span>
          <span class="text-[0.6875rem] leading-4 text-fg-3">
            {{ (row as BudgetRowView).committedLabel }} committed
          </span>
        </span>
      </template>

      <template #cell-reserved="{ row }">
        <span class="font-mono text-xs tabular-nums text-fg-2">{{ (row as BudgetRowView).reservedLabel }}</span>
      </template>

      <template #cell-limit="{ row }">
        <span class="font-mono text-xs tabular-nums text-fg-2">{{ (row as BudgetRowView).limitLabel }}</span>
      </template>

      <template #cell-state="{ row }">
        <IxBadge :tone="(row as BudgetRowView).stateTone">{{ (row as BudgetRowView).stateLabel }}</IxBadge>
      </template>
    </IxDataTable>

    <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
      <IxSourceLabel source="operator.budgets.reservations.v1 · design only" />
      <span class="text-[0.6875rem] leading-4 text-fg-3">
        A percentage is (committed + held) ÷ limit. Held money is not spend until it settles.
      </span>
    </div>
  </IxPanel>
</template>
