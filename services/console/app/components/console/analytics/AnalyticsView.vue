<script setup lang="ts">
import { computed, ref } from "vue"
import { Filter, Flag } from "@lucide/vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import AnalyticsBreakdownPanel from "./AnalyticsBreakdownPanel.vue"
import AnalyticsLatencyPanel from "./AnalyticsLatencyPanel.vue"
import AnalyticsTokensPanel from "./AnalyticsTokensPanel.vue"
import { useAnalyticsSurface, ANALYTICS_USAGE_CONTRACT } from "@/lib/analytics-content"
import { analyticsKpis } from "@/lib/analytics-detail"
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
 * One KPI row, two charts side by side and the breakdown table. The board's two
 * query tokens (range, group) are the page's URL state, so each renders as the
 * board's token shape and stays operable.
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
const filterFields = computed(() =>
  (surfaceData.data?.agents ?? []).map((row) => ({
    group: "Agent",
    field: `agent:${row.agent}`,
    label: row.agent,
  })),
)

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

function onFilterField(field: string): void {
  const [, value] = field.split(":")
  if (value) search.value = value
}

const unavailable = computed(() => surfaceData.status === "unavailable")
function retry(): void {
  void surfaceData.refresh()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-col gap-1">
      <h1 class="ix-page-title text-fg-1" tabindex="-1" data-page-title>Analytics</h1>
      <p class="text-sm text-fg-3">Where do spend, tokens and latency go over time?</p>
    </header>

    <IxQueryBar
      :tokens="[]"
      :text="search"
      label="Filter analytics"
      placeholder="Filter…"
      @submit="search = $event"
    >
      <template #actions>
        <label
          class="inline-flex h-6 items-stretch overflow-hidden rounded-md border border-line bg-raised font-mono text-xs"
        >
          <span class="flex items-center border-r border-line px-1.5 text-fg-3">range</span>
          <select
            class="cursor-pointer bg-transparent pr-1.5 pl-2 text-fg-1 outline-none"
            aria-label="Analytics range"
            :value="state.range"
            @change="onRange(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in rangeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>

        <label
          class="inline-flex h-6 items-stretch overflow-hidden rounded-md border border-line bg-raised font-mono text-xs"
        >
          <span class="flex items-center border-r border-line px-1.5 text-fg-3">group</span>
          <select
            class="cursor-pointer bg-transparent pr-1.5 pl-2 text-fg-1 outline-none"
            aria-label="Group analytics by"
            :value="state.dimension"
            @change="onDimension(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in dimensionOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>

        <IxFilterPopover :fields="filterFields" label="Filter analytics by agent" @select="onFilterField">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>

        <button
          type="button"
          disabled
          aria-disabled="true"
          title="Read-only"
          class="inline-flex h-6 cursor-not-allowed items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-3 opacity-60"
        >
          <Flag :size="13" :stroke-width="1.75" aria-hidden="true" />
          Save view
        </button>
      </template>
    </IxQueryBar>

    <IxVerdict
      v-if="unavailable"
      tone="unavailable"
      eyebrow="contract failed"
      title="Could not read analytics"
      body="Showing nothing rather than old data. Your filters are kept."
      meta="operator.analytics.usage.v1"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <PreviewStatePanel
      v-else
      :state="effectiveState"
      surface="Analytics"
      :contract="ANALYTICS_USAGE_CONTRACT"
      empty-title="0 agents match"
      empty-body="Clear the text filter."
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

      <template v-if="surfaceData.data">
        <IxKpiRow label="Analytics key figures">
          <IxKpi
            v-for="kpi in kpis"
            :key="kpi.id"
            :label="kpi.label"
            :value="kpi.value"
            :delta="kpi.delta"
            :delta-tone="kpi.deltaTone"
          />
        </IxKpiRow>

        <div class="grid min-w-0 gap-4 lg:grid-cols-2">
          <AnalyticsTokensPanel :hours="surfaceData.data.hours" />
          <AnalyticsLatencyPanel :hours="surfaceData.data.hours" />
        </div>

        <AnalyticsBreakdownPanel :rows="agents" :dimension="state.dimension" />

        <IxNotExposed
          label="Illustrative fixtures"
          reason="no operator route is served for this surface yet"
          source="design only"
        />
      </template>
    </PreviewStatePanel>
  </div>
</template>
