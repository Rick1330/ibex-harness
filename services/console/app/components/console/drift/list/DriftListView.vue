<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue"
import { ArrowDownUp, Search } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import DriftComparisonChart from "./DriftComparisonChart.vue"
import DriftMetricsTable from "./DriftMetricsTable.vue"
import DriftPreviewPanel from "./DriftPreviewPanel.vue"
import DriftSignalTable from "./DriftSignalTable.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { DRIFT_SORTS, type DriftListState } from "@/lib/govern-query"
import {
  driftComparison,
  driftSuspectedCauses,
  type DriftSeverity,
  type DriftState,
} from "@/lib/drift-preview"
import {
  driftComparisonRows,
  driftFacets,
  driftSignalRows,
  driftStats,
} from "@/lib/drift-view"
import { useDriftPreview } from "@/lib/drift-content"

/**
 * Drift (board 42), platform tier, preview.
 *
 * The head is the board's comparison: one certified baseline against the current
 * week, the five metrics, and a "likely cause" strip that says "correlation only".
 * Below it is the signal inbox the surface already had. Both read labelled
 * fixtures through `useSurfaceData`; no request is issued.
 *
 * The drift codec in `govern-query` owns the URL (state, severity, owner, agent,
 * cause, sort and free text), so every filter round-trips.
 */
const props = defineProps<{ state: DriftListState }>()
const emit = defineEmits<{ update: [state: DriftListState] }>()

const preview = useDriftPreview()

function update(patch: Partial<DriftListState>): void {
  emit("update", { ...props.state, ...patch })
}

const comparison = computed(() => preview.data?.comparison ?? driftComparison)
const comparisonRows = computed(() => driftComparisonRows(comparison.value))
const signals = computed(() => preview.data?.signals ?? [])
const rows = computed(() => driftSignalRows(props.state))
const stats = computed(() => driftStats(rows.value))
const facets = computed(() => driftFacets(props.state))

const selectedId = ref<string | null>(null)
onMounted(() => {
  if (!selectedId.value && rows.value[0]) selectedId.value = rows.value[0].id
})
watch(rows, (next) => {
  if (selectedId.value && next.some((row) => row.id === selectedId.value)) return
  selectedId.value = next[0]?.id ?? null
})
const selected = computed(() => signals.value.find((signal) => signal.id === selectedId.value) ?? null)

const unavailable = computed(() => preview.status === "unavailable")
const partial = computed(() => preview.status === "partial")
const authStatus = computed<401 | 403 | null>(() => null)

let searchTimer: ReturnType<typeof setTimeout> | null = null
function onSearch(value: string): void {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => update({ q: value }), 150)
}

function onFacetToggle(field: string, value: string, selectedValue: boolean): void {
  if (field === "state") {
    update({ state: selectedValue ? (value as DriftState) : "active" })
    return
  }
  if (field === "severity") {
    update({ severity: selectedValue ? (value as DriftSeverity) : "all" })
    return
  }
  if (field === "owner") {
    update({ owner: selectedValue ? value : "all" })
    return
  }
  if (field === "agent") {
    update({ agent: selectedValue ? value : "all" })
    return
  }
  if (field === "cause") {
    update({ cause: selectedValue ? "recent" : "all" })
  }
}

function clearFilters(): void {
  update({ q: "", state: "active", severity: "all", owner: "all", agent: "all", cause: "all" })
}

function onSort(value: string): void {
  update({ sort: value as DriftListState["sort"] })
}

const sortValue = computed(() => props.state.sort)

const causeFacet = computed(() => ({
  field: "cause",
  label: "Cause",
  values: [
    {
      value: "recent",
      label: "Has a suspected cause",
      count: rows.value.filter((row) => driftSuspectedCauses(row).length > 0).length,
      selected: props.state.cause === "recent",
    },
  ],
}))

const allFacets = computed(() => [...facets.value, causeFacet.value])

const headerNotes = [
  {
    lead: "What this surface is.",
    body: "Drift is a platform-tier preview. No drift route is served, so the comparison and the inbox are illustrative fixtures and the page issues no request.",
  },
  {
    lead: "Correlation is not a cause.",
    body: "A suspected cause is a recorded change near the first out-of-band point. It is shown as correlation only; nothing here attributes the drift to it.",
  },
  {
    lead: "The band is the certified baseline.",
    body: "Inside/outside uses the baseline ± tolerance. A sampled baseline is labelled sampled; it is never presented as certified.",
  },
]

function retry(): void {
  void preview.refresh()
}
</script>

<template>
  <div class="mx-auto flex w-full max-w-[120rem] min-w-0 flex-1 flex-col gap-4 pb-2">
    <ConsolePageHeader
      title="Drift"
      state="illustrative"
      verdict="Platform-tier preview. No drift route is served; the comparison and signals are illustrative fixtures."
      contract="operator.drift.read.v1 [needs backend]"
      scope="Platform · organization"
      range="30 d baseline vs this week"
      coverage="Preview fixtures · no drift read model connected"
      :notes="headerNotes"
    >
      <div class="text-sm text-fg-3">Has behaviour moved away from its baseline?</div>
    </ConsolePageHeader>

    <IxVerdict
      v-if="authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read drift"
      body="Sign in with a session that can read this organization. No fixture rows are substituted."
      sign-in
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <IxVerdict
      v-else-if="authStatus === 403"
      tone="unavailable"
      eyebrow="Live operator read"
      title="This session cannot read drift"
      body="The signed-in session lacks the drift read grant."
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <IxVerdict
      v-else-if="unavailable"
      tone="unavailable"
      eyebrow="Preview read"
      title="Drift comparison unavailable"
      :body="`${preview.reason ?? 'The drift fixture did not resolve.'} Showing nothing rather than stale rows. Your filters are kept.`"
      meta="operator.drift.read.v1 · no route served · no request id (preview)"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <IxVerdict
      v-else-if="partial"
      tone="attention"
      eyebrow="Degraded"
      :title="preview.reason ?? 'Drift data is partial'"
      body="Missing fields render as not exposed; no value is estimated."
    />

    <template v-else>
      <IxKpiRow label="Drift counters" wrap>
        <IxKpi label="Signals" :value="formatGovernNumber(rows.length)" helper="matching this view" />
        <IxKpi label="Open" :value="formatGovernNumber(stats.open)" helper="not reviewed" />
        <IxKpi label="Acknowledged" :value="formatGovernNumber(stats.acknowledged)" helper="someone is looking" />
        <IxKpi label="Critical" :value="formatGovernNumber(stats.critical)" helper="severity, not state" />
        <IxKpi label="Unowned" :value="formatGovernNumber(stats.unowned)" helper="no owner recorded" />
      </IxKpiRow>

      <IxPanel :title="comparison.metric" :sub="comparison.window" flush>
        <template #actions>
          <span class="inline-flex items-center gap-4 text-xs text-fg-2">
            <span class="inline-flex items-center gap-1.5">
              <span class="block h-0.5 w-4 rounded bg-fg-off" aria-hidden="true" />
              baseline
            </span>
            <span class="inline-flex items-center gap-1.5">
              <span class="block h-0.5 w-4 rounded bg-viz-1" aria-hidden="true" />
              now
            </span>
          </span>
          <IxChip mono dashed>Preview · fixtures</IxChip>
        </template>
        <div class="px-4 py-3">
          <DriftComparisonChart :comparison="comparison" />
        </div>
      </IxPanel>

      <div class="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <IxPanel title="Metrics against baseline" :sub="`agent: ${comparison.agent.name}`" flush>
          <template #actions>
            <IxChip mono dashed>Preview · fixtures</IxChip>
          </template>
          <DriftMetricsTable :rows="comparisonRows" />
        </IxPanel>

        <IxPanel title="Likely cause" sub="correlation only">
          <dl class="flex flex-col">
            <div
              v-for="cause in comparison.causes"
              :key="cause.label"
              class="flex items-center justify-between gap-3 border-b border-line-subtle py-2 last:border-b-0"
            >
              <dt class="text-xs text-fg-3">{{ cause.label }}</dt>
              <dd
                class="font-mono text-xs"
                :class="cause.tone === 'warn' ? 'text-warn' : cause.tone === 'ok' ? 'text-ok' : 'text-fg-2'"
              >
                {{ cause.value }}
              </dd>
            </div>
          </dl>
          <p class="mt-2 text-[0.6875rem] leading-4 text-fg-3">
            A cause is a recorded change near the first out-of-band point. It is not proof of causation.
          </p>
        </IxPanel>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <label class="flex h-8 min-w-64 flex-1 items-center gap-2 rounded-lg border border-line-strong bg-surface px-2.5">
          <Search :size="15" :stroke-width="1.75" class="shrink-0 text-fg-3" aria-hidden="true" />
          <span class="sr-only">Search drift signals</span>
          <input
            type="search"
            aria-label="Search drift signals"
            class="min-w-0 flex-1 bg-transparent text-[0.84375rem] text-fg-1 placeholder:text-fg-3 focus:outline-none"
            placeholder="Filter by metric, agent, cause…"
            :value="state.q"
            @input="onSearch(($event.target as HTMLInputElement).value)"
          >
        </label>
        <label class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-2 text-xs text-fg-2">
          <ArrowDownUp :size="12" :stroke-width="1.9" aria-hidden="true" />
          <span class="sr-only">Sort drift signals</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Sort drift signals"
            :value="sortValue"
            @change="onSort(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="sort in DRIFT_SORTS" :key="sort" :value="sort">
              {{ sort === "severity" ? "Severity, then oldest" : sort === "opened" ? "Oldest first" : "Biggest change" }}
            </option>
          </select>
        </label>
      </div>

      <div class="grid min-w-0 items-start gap-4 lg:grid-cols-[300px_minmax(0,1fr)_380px]">
        <IxFacetPanel
          class="min-w-0"
          :facets="allFacets"
          :local-count="signals.length"
          local-note="Filtered locally · illustrative fixture"
          @toggle="onFacetToggle"
          @clear="clearFilters"
        />

        <IxPanel title="Drift signals" :sub="`${rows.length} shown`" flush class="min-w-0">
          <template #actions>
            <IxChip mono dashed>Preview · fixtures</IxChip>
          </template>

          <div v-if="rows.length === 0" class="p-4">
            <div class="rounded-lg border border-line-subtle bg-surface px-4 py-6" role="status">
              <h3 class="text-sm font-semibold text-fg-1">No drift signals match these filters</h3>
              <p class="mt-1 max-w-prose text-xs leading-5 text-fg-2">
                No open or acknowledged signal matches the current filters. Clear the filters, or widen the state
                facet to include resolved signals.
              </p>
              <button type="button" class="ix-button-secondary mt-3 h-8 px-3 text-xs" @click="clearFilters">
                Clear filters
              </button>
            </div>
          </div>

          <DriftSignalTable v-else :rows="rows" :selected-id="selectedId" :loading="preview.pending" @select="selectedId = $event" />
        </IxPanel>

        <DriftPreviewPanel :signal="selected" class="min-w-0" />
      </div>

      <div class="flex flex-wrap items-center gap-2 text-[0.6875rem] leading-4 text-fg-3">
        <span>Default view shows open and acknowledged signals, sorted by severity then oldest. Bands use the certified baseline ± tolerance.</span>
      </div>

      <IxNotExposed
        label="Live drift feed"
        reason="no operator route is served for this surface yet"
        source="operator.drift.read.v1"
      />
    </template>
  </div>
</template>
