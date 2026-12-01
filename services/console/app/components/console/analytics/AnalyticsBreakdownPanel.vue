<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import type { AnalyticsAgentRow } from "@/lib/analytics-content"
import type { Dimension } from "@/lib/analytics-preview"
import {
  ANALYTICS_DIMENSION_HEADERS,
  analyticsAgentViews,
  dimensionModelled,
  type AnalyticsAgentView,
} from "@/lib/analytics-detail"

/**
 * "By agent" (board 44): the board's five columns over the four modelled agent
 * scopes. Any other grouping renders the dashed not-exposed row naming the
 * contract that would carry it, rather than re-labelling the same rows.
 */
const props = defineProps<{ rows: AnalyticsAgentRow[]; dimension: Dimension }>()

const modelled = computed(() => dimensionModelled(props.dimension))
const views = computed(() => analyticsAgentViews(props.rows))

const columns = computed(() => [
  { key: "name", header: ANALYTICS_DIMENSION_HEADERS[props.dimension] },
  { key: "sessions", header: "Sessions", align: "right" as const, mono: true, width: "6.875rem" },
  { key: "tokens", header: "Tokens", align: "right" as const, mono: true, width: "6.875rem" },
  { key: "spend", header: "Spend", align: "right" as const, mono: true, width: "6.875rem" },
  { key: "p95", header: "p95", align: "right" as const, mono: true, width: "6.25rem" },
])

const rowKey = (row: never): string => (row as AnalyticsAgentView).id
</script>

<template>
  <IxPanel :title="`By ${dimension}`" flush>
    <template #actions>
      <IxPreviewChip />
    </template>

    <IxDataTable
      v-if="modelled"
      :columns="columns"
      :rows="views"
      :label="`Usage by ${dimension}, from the labelled preview fixture`"
      :row-key="rowKey"
      density="tall"
      empty-label="No rows in this window."
    >
      <template #cell-name="{ row }">
        <span class="flex min-w-0 items-center gap-2">
          <span
            class="inline-flex size-5 shrink-0 items-center justify-center rounded-md border border-line-subtle bg-raised font-mono text-[0.625rem] text-fg-2"
            aria-hidden="true"
          >{{ (row as AnalyticsAgentView).initial }}</span>
          <span class="truncate text-[0.8125rem] font-medium text-fg-1">{{ (row as AnalyticsAgentView).agent }}</span>
        </span>
      </template>
      <template #cell-sessions="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as AnalyticsAgentView).sessionsLabel }}</span>
      </template>
      <template #cell-tokens="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as AnalyticsAgentView).tokensLabel }}</span>
      </template>
      <template #cell-spend="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as AnalyticsAgentView).spendLabel }}</span>
      </template>
      <template #cell-p95="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as AnalyticsAgentView).latencyLabel }}</span>
      </template>
    </IxDataTable>

    <div v-else class="p-4">
      <IxNotExposed
        :label="`${ANALYTICS_DIMENSION_HEADERS[dimension]} breakdown`"
        reason="not modelled in this fixture"
        source="operator.analytics.breakdown.v1"
      />
    </div>
  </IxPanel>
</template>
