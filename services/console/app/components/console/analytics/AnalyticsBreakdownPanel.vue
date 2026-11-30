<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import type { AnalyticsAgentRow } from "@/lib/analytics-content"
import type { Dimension } from "@/lib/analytics-preview"
import {
  ANALYTICS_DIMENSION_HEADERS,
  analyticsAgentViews,
  dimensionModelled,
  type AnalyticsAgentView,
} from "@/lib/analytics-detail"

/**
 * "By agent" (board 44).
 *
 * The board's four columns of figures for four agent scopes. The first header
 * follows the grouping the URL asks for. Only the agent grouping is modelled, so
 * any other grouping renders the not-exposed row naming the contract that would
 * carry it, instead of re-labelling the same four rows as models or providers.
 */
const props = defineProps<{ rows: AnalyticsAgentRow[]; dimension: Dimension }>()

const modelled = computed(() => dimensionModelled(props.dimension))
const views = computed(() => analyticsAgentViews(props.rows))

const columns = computed(() => [
  { key: "name", header: ANALYTICS_DIMENSION_HEADERS[props.dimension] },
  { key: "sessions", header: "Sessions", align: "right" as const, mono: true, width: "9rem" },
  { key: "tokens", header: "Tokens", align: "right" as const, mono: true, width: "9rem" },
  { key: "spend", header: "Spend", align: "right" as const, mono: true, width: "9rem" },
  { key: "p95", header: "p95", align: "right" as const, mono: true, width: "8rem" },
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
            class="inline-flex size-6 shrink-0 items-center justify-center rounded-full border border-line-subtle bg-raised font-mono text-[0.6875rem] text-fg-2"
            aria-hidden="true"
          >{{ (row as AnalyticsAgentView).initial }}</span>
          <span class="truncate text-sm font-medium text-fg-1">{{ (row as AnalyticsAgentView).agent }}</span>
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
      <p class="mt-2 text-xs leading-5 text-fg-3">
        The fixture models the agent grouping only. Re-labelling the same four rows as models or providers
        would be an invented slice, so nothing is shown for this grouping.
      </p>
    </div>

    <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
      <IxSourceLabel source="operator.analytics.usage.v1 · design only" />
      <span class="text-[0.6875rem] leading-4 text-fg-3">
        The four agent scopes are the modelled breakdown; the KPI row above covers every scope.
      </span>
    </div>
  </IxPanel>
</template>
