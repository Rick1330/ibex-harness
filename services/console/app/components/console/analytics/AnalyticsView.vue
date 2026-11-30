<script setup lang="ts">
import { computed, ref } from "vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import AnalyticsBreakdownPanel from "./AnalyticsBreakdownPanel.vue"
import AnalyticsLatencyPanel from "./AnalyticsLatencyPanel.vue"
import AnalyticsTokensPanel from "./AnalyticsTokensPanel.vue"
import { useAnalyticsSurface, ANALYTICS_USAGE_CONTRACT } from "@/lib/analytics-content"
import { analyticsKpis, rangeShortLabel } from "@/lib/analytics-detail"
import {
  ANALYTICS_RANGES,
  ANALYTICS_RANGE_LABELS,
  DIMENSIONS,
  DIMENSION_LABELS,
  type AnalyticsRange,
  type Dimension,
} from "@/lib/analytics-preview"
import type { AnalyticsListState } from "@/lib/govern-query"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The Analytics page (board 44).
 *
 * The fixture is read through `useAnalyticsSurface`; the surface is a design-only
 * preview, so `readLive` throws and the seam renders the labelled fixture.
 *
 * The query bar edits the two choices the URL already carries — `range` and
 * `dimension` — and the local text field narrows the breakdown rows on screen
 * only. It is not written to the URL because `AnalyticsListState` has no query
 * field and the console's query language belongs to the contracts that support
 * server filtering; the panel says "Filtered locally" so the reader is not told
 * otherwise.
 *
 * The KPI row covers the selected range. Both charts cover the last 24 hours,
 * which is what their axes and sub-labels say. The About disclosure names the
 * difference, so the two windows are never read as one number.
 */
const props = defineProps<{ state: AnalyticsListState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: AnalyticsListState] }>()

const surfaceData = useAnalyticsSurface()
const search = ref("")

const totals = computed(() => surfaceData.data?.ranges[props.state.range] ?? null)
const kpis = computed(() => (totals.value ? analyticsKpis(totals.value, props.state.range) : []))

const agents = computed(() => {
  const rows = surfaceData.data?.agents ?? []
  const needle = search.value.trim().toLowerCase()
  if (!needle) return rows
  return rows.filter((row) => row.agent.toLowerCase().includes(needle))
})

const effectiveState = computed<PreviewState>(() =>
  props.previewState === "fixture" && agents.value.length === 0 ? "empty" : props.previewState,
)

const rangeOptions = ANALYTICS_RANGES.map((value) => ({ value, label: ANALYTICS_RANGE_LABELS[value] }))
const dimensionOptions = DIMENSIONS.map((value) => ({ value, label: DIMENSION_LABELS[value] }))

const notes = [
  {
    lead: "Nothing here is served.",
    body: "operator.analytics.usage.v1 is the intended contract. No operator route serves it, so every figure and series is a labelled fixture.",
  },
  {
    lead: "Two windows, each labelled.",
    body: "The KPI row covers the selected range (7, 14 or 30 days). Both charts plot the last 24 hours, which is what their axes and sub-labels say. Reading a chart as a range total would be wrong.",
  },
  {
    lead: "A projection is not a certified record.",
    body: "Usage analytics would be derived from ClickHouse-style projections. A projection can show a trend; it cannot certify billing, deletion, or audit completeness.",
  },
  {
    lead: "What the table does not cover.",
    body: "Only the agent grouping is modelled, and the four rows are the largest agent scopes. The KPI row covers every scope, so the rows do not sum to it. Model and provider groupings are not modelled and say so.",
  },
  {
    lead: "The text filter is local.",
    body: "The search field narrows the four rows on screen only. It is not written to the URL, because this state has no query field and a copied link would not reproduce it.",
  },
]

function update(patch: Partial<AnalyticsListState>): void {
  emit("update", { ...props.state, ...patch })
}

function onRange(value: string): void {
  const range = (ANALYTICS_RANGES as readonly string[]).includes(value) ? (value as AnalyticsRange) : "14d"
  update({ range })
}

function onDimension(value: string): void {
  const dimension = (DIMENSIONS as readonly string[]).includes(value) ? (value as Dimension) : "agent"
  update({ dimension })
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Analytics"
      state="illustrative"
      :verdict="
        totals
          ? `Preview renders ${rangeShortLabel(state.range)} of usage analytics over the modelled agent scopes. The usage contract is not served, so no figure is billing or service-objective evidence.`
          : 'Preview renders usage analytics. The usage contract is not served, so no figure is billing evidence.'
      "
      :contract="`${ANALYTICS_USAGE_CONTRACT} · design only`"
      scope="Organization · projected usage"
      :range="`${rangeShortLabel(state.range)} totals · last 24 h charts`"
      :observed="surfaceData.data?.observedAt"
      coverage="0% live · illustrative only"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">Where do spend, tokens and latency go over time?</div>
    </ConsolePageHeader>

    <IxQueryBar
      :tokens="[]"
      :text="search"
      label="Filter analytics"
      placeholder="Filter the breakdown by agent name…"
      @submit="search = $event"
    >
      <template #actions>
        <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="text-fg-3">Range</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Analytics range"
            :value="state.range"
            @change="onRange(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in rangeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>

        <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="text-fg-3">Group</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Group analytics by"
            :value="state.dimension"
            @change="onDimension(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in dimensionOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
      </template>
    </IxQueryBar>

    <PreviewStatePanel
      :state="effectiveState"
      surface="Analytics"
      :contract="ANALYTICS_USAGE_CONTRACT"
      empty-title="No agent matches this view"
      empty-body="Clear the text filter to show the four modelled agent scopes."
    >
      <template #skeleton>
        <div class="flex min-w-0 flex-col gap-3">
          <div class="ix-kpi-row" aria-hidden="true">
            <span v-for="index in 5" :key="index" class="h-16 flex-1 animate-pulse border-r border-line-subtle bg-raised/40" />
          </div>
          <div class="grid gap-4 lg:grid-cols-2">
            <span v-for="index in 2" :key="index" class="h-64 animate-pulse rounded-[10px] bg-raised" />
          </div>
        </div>
      </template>

      <div v-if="surfaceData.data" class="flex min-w-0 flex-col gap-4">
        <IxKpiRow label="Analytics key figures">
          <IxKpi
            v-for="kpi in kpis"
            :key="kpi.id"
            :label="kpi.label"
            :value="kpi.value"
            :delta="kpi.delta"
            :delta-tone="kpi.deltaTone"
            :helper="kpi.helper"
          />
        </IxKpiRow>

        <div class="grid min-w-0 gap-4 lg:grid-cols-2">
          <AnalyticsTokensPanel :hours="surfaceData.data.hours" />
          <AnalyticsLatencyPanel :hours="surfaceData.data.hours" />
        </div>

        <AnalyticsBreakdownPanel :rows="agents" :dimension="state.dimension" />

        <div class="flex flex-wrap items-center justify-between gap-2">
          <IxNotExposed
            label="Illustrative fixtures"
            reason="no operator route is served for this surface yet"
            source="design only"
          />
          <span v-if="search.trim()" class="font-mono text-[0.6875rem] text-fg-3">
            Filtered locally · {{ agents.length }} of {{ surfaceData.data.agents.length }} agent scopes
          </span>
        </div>
      </div>
    </PreviewStatePanel>
  </div>
</template>
