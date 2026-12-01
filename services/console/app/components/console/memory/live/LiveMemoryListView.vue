<script setup lang="ts">
import { computed, ref, watch } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AuthVerdict from "@/components/console/auth/AuthVerdict.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
import MemoryColumnsMenu from "./MemoryColumnsMenu.vue"
import MemoryFilterPanel from "./MemoryFilterPanel.vue"
import MemoryTable from "./MemoryTable.vue"
import MemoryEmptyState from "@/components/console/memory/list/MemoryEmptyState.vue"
import MemoryFilterBar from "@/components/console/memory/list/MemoryFilterBar.vue"
import MemoryPreviewPanel from "@/components/console/memory/list/MemoryPreviewPanel.vue"
import PreviewDock from "@/components/console/preview/PreviewDock.vue"
import { useOperatorAgents, useOperatorMemories } from "@/composables/useOperatorData"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { parseQuery, type QueryClause, type QueryState } from "@/lib/query"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import {
  DEFAULT_MEMORY_COLUMNS,
  MEMORY_CATEGORY_ORDER,
  MEMORY_STATUS_ORDER,
  memoryAgentFilterOptions,
  type MemoryColumnId,
  type MemoryConfidenceBucket,
  type MemoryFlag,
  type MemorySegment,
} from "@/lib/memory-list"
import {
  activeSavedView,
  buildMemoryFacets,
  buildMemoryRows,
  confidenceFacet,
  countWithoutClause,
  facetSelection,
  filterMemoryRowsByQuery,
  groupMemoryRows,
  memoryFlagsFacet,
  savedViewById,
  searchTextOf,
  setSearchText,
  sortMemoryRows,
  toggleConfidenceBucket,
  toggleFacetValue,
  toggleFlag,
  MEMORY_SAVED_VIEWS,
  MEMORY_SORT_FIELDS,
  MEMORY_SORT_LABELS,
  type MemoryRangePreset,
  type MemoriesViewState,
} from "@/lib/memory-view"
import { memoryContentByMemory, presetWindow, rangeLabel, useProposedMemoryIndex } from "@/lib/memory-content"
import { describeMemoryReadFailure, memoryFailureMeta, type MemoryReadFailure } from "@/lib/memory-read"
import { formatGovernNumber } from "@/lib/govern-format"
import { serializeLiveMemoryQuery } from "~~/shared/operator/memory-query"
import type { MemoryCategory, MemoryStatus } from "~~/shared/operator/contracts"

/**
 * The Memories index (board 20, with boards 03/04/05 behaviour).
 *
 * Reads:
 * - `operator.memories.read.v1` through `useOperatorMemories`: a failed read
 *   renders the error verdict and **no rows**, so nothing downstream can fall
 *   back to a fixture.
 * - the agents page, for the Agent column join (the API has no agents-by-id read).
 * - the proposed memory contract through the seam, marked "Proposed contract"
 *   wherever it is shown.
 *
 * State: the page owns the URL (`pages/memories/index.vue`); this view emits a new
 * `MemoriesViewState` for every edit. Request-scoped fields reset the cursor;
 * page-scoped filters do not, because they do not change what was read.
 */
const props = defineProps<{ state: MemoriesViewState; returnTo: string }>()
const emit = defineEmits<{ update: [state: MemoriesViewState] }>()

const HEADER_NOTES = [
  {
    lead: "What this contract does not carry.",
    body: "Content, embeddings, and free-form metadata are not part of this contract and are not shown.",
  },
  {
    lead: "Counts describe this page, not the organization.",
    body: "Segment and saved-view counts cover the rows loaded on this page. The API returns no organization total, so none is claimed.",
  },
  {
    lead: "Where the text and retrieval list come from.",
    body: "Remembered text, lifecycle events and the retrieval list render a proposed memory contract (v2-contracts/memory). They are marked proposed wherever they appear, and no served route carries them.",
  },
]

/** The API's page cap. The join cannot see agents outside this page. */
const AGENT_PAGE_QUERY = new URLSearchParams({ limit: "100" })

const memoriesState = useOperatorMemories(() => serializeLiveMemoryQuery(props.state.live))

const agentsState = useOperatorAgents(() => AGENT_PAGE_QUERY)

const memories = computed(() => memoriesState.data.value?.data ?? [])
const pagination = computed(() => memoriesState.data.value?.pagination ?? null)
const agents = computed(() => agentsState.data.value?.data ?? [])
const agentReadFailed = computed(() => Boolean(agentsState.error.value))

const pending = computed(() => memoriesState.status.value === "pending")
const loading = computed(() => pending.value && !memoriesState.data.value && !memoriesState.error.value)
const refreshing = computed(() => pending.value && memoriesState.data.value !== null)
const failure = computed<MemoryReadFailure | null>(() =>
  memoriesState.error.value ? describeMemoryReadFailure(memoriesState.error.value) : null,
)
const authStatus = computed<401 | 403 | null>(() =>
  failure.value?.status === 401 || failure.value?.status === 403 ? failure.value.status : null,
)
const unavailable = computed(() => Boolean(memoriesState.error.value) && authStatus.value === null)
const failureDetail = computed(
  () => failure.value?.message ?? "The operator API did not return a verified snapshot.",
)
const meta = computed(() => memoryFailureMeta(failure.value))

/**
 * The refusal sentence this page has always shown. `AuthVerdict` owns the block,
 * the tone, the contract line and the 401/403 remedy; only the page's own
 * wording is passed in, so no page re-implements the refusal to keep its copy.
 */
const authCopy = computed(() =>
  authStatus.value === 403
    ? {
        title: "This session cannot read the memory index",
        body: "The signed-in session lacks the operator.memories.read.v1 grant. Signing in again does not grant it; an owner has to change the role.",
      }
    : {
        title: "An operator session is required to read memories",
        body: "Sign in with a session that can read this organization. No fixture rows are substituted.",
      },
)

const proposed = useProposedMemoryIndex()
const contentByMemoryId = computed(() => memoryContentByMemory(proposed))

const built = computed(() =>
  buildMemoryRows(memories.value, agents.value, contentByMemoryId.value, agentReadFailed.value),
)
const allRows = computed(() => built.value.rows)
const predicates = computed(() => built.value.predicates)

const filtered = computed(() => filterMemoryRowsByQuery(allRows.value, predicates.value, props.state.query))

const STATUS_VALUES = new Set<string>(MEMORY_STATUS_ORDER)
const CATEGORY_VALUES = new Set<string>(MEMORY_CATEGORY_ORDER)

const segments = computed<MemorySegment[]>(() => {
  const counts = new Map<string, number>()
  for (const row of filtered.value) counts.set(row.status, (counts.get(row.status) ?? 0) + 1)
  const list: MemorySegment[] = [{ id: "all", label: "All memories", count: filtered.value.length }]
  for (const status of MEMORY_STATUS_ORDER) {
    const count = counts.get(status) ?? 0
    if (count > 0) {
      const label = status === "merged_into" ? "Merged" : status.charAt(0).toUpperCase() + status.slice(1)
      list.push({ id: status, label, count })
    }
  }
  return list
})

const segment = ref<MemorySegment["id"]>("all")
const activeSegment = computed<MemorySegment["id"]>(() =>
  segments.value.some((entry) => entry.id === segment.value) ? segment.value : "all",
)
watch(activeSegment, (value) => {
  segment.value = value
})

const segmentTabs = computed(() => segments.value.map((entry) => ({ id: entry.id, label: entry.label })))
const segmentBadges = computed(() => Object.fromEntries(segments.value.map((entry) => [entry.id, String(entry.count)])))

const visible = computed(() =>
  activeSegment.value === "all" ? filtered.value : filtered.value.filter((row) => row.status === activeSegment.value),
)
const sorted = computed(() => sortMemoryRows(visible.value, props.state.query.sort))
const groups = computed(() => groupMemoryRows(sorted.value, props.state.query.group ?? "category"))
const shownRows = computed(() => groups.value.flatMap((group) => group.rows))

const facets = computed(() => buildMemoryFacets(allRows.value, predicates.value, props.state.query))
const flags = computed(() => memoryFlagsFacet(allRows.value, predicates.value, props.state.query))
const confidence = computed(() => confidenceFacet(allRows.value, predicates.value, props.state.query))

const activeView = computed(() => {
  const declared = activeSavedView(props.state.query)
  if (declared) return declared
  return props.state.query.clauses.length === 0 ? "all" : null
})
const views = computed(() =>
  MEMORY_SAVED_VIEWS.map((view) => ({ id: view.id, label: view.label, active: view.id === activeView.value })),
)
const viewNote = computed(() => savedViewById(activeView.value)?.note ?? null)

const selectedId = ref<string | null>(null)
// Derived, not watched: the first visible row is the default selection, so the
// server and the hydrated client render the same preview on the first pass (a
// watcher that runs at setup on one side only is a hydration mismatch).
const selectedRowId = computed(() => {
  const rows = shownRows.value
  if (rows.length === 0) return null
  return rows.some((row) => row.id === selectedId.value) ? selectedId.value : rows[0]!.id
})
const selectedRow = computed(() => shownRows.value.find((row) => row.id === selectedRowId.value) ?? null)
/** Board 94: below 1536 the preview is a drawer, opened from the selected row. */
const previewOpen = ref(false)

// Board 94: the facet panel decides its own container (inline at 1536, a
// popover at 1280, a sheet below), so the page keeps the slot open at every
// width. Closing it here would leave the sheet with no entry point on a phone,
// where the toolbar toggle is the only other control.
const filtersOpen = ref(true)
const columns = ref<MemoryColumnId[]>([...DEFAULT_MEMORY_COLUMNS])

const resultText = computed(() => {
  if (loading.value) return "Reading the page…"
  return `${formatGovernNumber(shownRows.value.length)} of ${formatGovernNumber(allRows.value.length)} match`
})

/**
 * Board 05: a count is a claim about a read that resolved. A failed read renders
 * no coverage sentence rather than "0 rows in one cursor page", which would claim
 * the page was read and held nothing.
 */
const coverage = computed(() => {
  if (loading.value) return "Reading live data"
  if (unavailable.value || authStatus.value !== null) return ""
  return `${allRows.value.length} rows in one cursor page`
})

const verdict = computed(() => {
  if (loading.value) return "Reading the memory index…"
  if (authStatus.value === 401) return "An operator session is required to read memories"
  if (authStatus.value === 403) return "This session cannot read the memory index"
  if (unavailable.value) return "Could not read memories"
  return `${shownRows.value.length} of ${allRows.value.length} memories on this page shown`
})

const range = computed(() => rangeLabel(props.state.query.range))
const latestCreated = computed(() => {
  const times = allRows.value.map((row) => Date.parse(row.createdAt)).filter((value) => Number.isFinite(value))
  return times.length === 0 ? null : new Date(Math.max(...times)).toISOString()
})

const kpis = computed(() => {
  const rows = allRows.value
  const retrievals = rows.reduce((sum, row) => sum + row.retrievalCount, 0)
  return [
    { label: "Memories", value: formatGovernNumber(rows.length), helper: "on this page" },
    { label: "Retrievals recorded", value: formatGovernNumber(retrievals), helper: "sum of recorded counters" },
    { label: "Never retrieved", value: formatGovernNumber(rows.filter((row) => row.neverRetrieved).length), helper: "no retrieval recorded" },
    {
      label: "Quarantined",
      value: formatGovernNumber(rows.filter((row) => row.status === "quarantined").length),
      helper: "review",
    },
    {
      label: "Superseded",
      value: formatGovernNumber(rows.filter((row) => row.status === "superseded").length),
      helper: "replaced by a newer memory",
    },
  ]
})

/* Actions ---------------------------------------------------------------- */

function emitQuery(next: QueryState, resetCursor = false): void {
  const statuses = facetSelection(next, "status").filter((value): value is MemoryStatus => STATUS_VALUES.has(value))
  const categories = facetSelection(next, "category").filter((value): value is MemoryCategory =>
    CATEGORY_VALUES.has(value),
  )
  const live = {
    ...props.state.live,
    status: statuses.length === 1 ? statuses[0]! : null,
    category: categories.length === 1 ? categories[0]! : null,
    cursor: resetCursor ? null : props.state.live.cursor,
  }
  emit("update", { live, query: next })
}

function emitLive(patch: Partial<MemoriesViewState["live"]>): void {
  emit("update", { live: { ...props.state.live, cursor: null, ...patch }, query: props.state.query })
}

function onSearch(value: string): void {
  emitQuery(setSearchText(props.state.query, value))
}

function onSubmit(text: string): void {
  const parsed = parseQuery(text)
  const query = props.state.query
  const clauses: QueryClause[] = [...query.clauses, ...parsed.state.clauses]
  emitQuery({
    clauses,
    range: parsed.state.range.preset || parsed.state.range.from || parsed.state.range.to ? parsed.state.range : query.range,
    sort: parsed.state.sort ?? query.sort,
    group: parsed.state.group ?? query.group,
    view: null,
  })
}

function onRemoveToken(index: number): void {
  emitQuery({ ...props.state.query, clauses: props.state.query.clauses.filter((_, cursor) => cursor !== index), view: null })
}

function onSavedView(id: string): void {
  const view = savedViewById(id)
  if (!view) return
  const applied = view.apply(props.state.query)
  if (id === "superseded_week") {
    const window = presetWindow(latestCreated.value, "7d")
    emitQuery({ ...applied, range: { preset: "7d", from: window?.from ?? null, to: window?.to ?? null } }, true)
    return
  }
  emitQuery(applied, true)
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  const requestScoped = field === "status" || field === "category"
  emitQuery(toggleFacetValue(props.state.query, field, value, selected), requestScoped)
}

function onFlagToggle(flag: MemoryFlag): void {
  emitQuery(toggleFlag(props.state.query, flag))
}

function onConfidenceToggle(bucket: MemoryConfidenceBucket): void {
  emitQuery(toggleConfidenceBucket(props.state.query, bucket))
}

function onGroup(value: string | null): void {
  emitQuery({ ...props.state.query, group: value, view: null })
}

function onSort(value: string): void {
  const [field, direction] = value.startsWith("-") ? [value.slice(1), "desc"] : [value, "asc"]
  if (!(MEMORY_SORT_FIELDS as readonly string[]).includes(field!)) return
  emitQuery({ ...props.state.query, sort: { field, direction: direction as "asc" | "desc" }, view: null })
}

function sortValue(): string {
  const sort = props.state.query.sort
  if (!sort) return "-created"
  return `${sort.direction === "desc" ? "-" : ""}${sort.field}`
}

function onPreset(value: string): void {
  if (value === "") {
    emitQuery({ ...props.state.query, range: { preset: null, from: null, to: null }, view: null })
    return
  }
  const preset = value as MemoryRangePreset
  const window = presetWindow(latestCreated.value, preset)
  emitQuery({
    ...props.state.query,
    range: { preset, from: window?.from ?? null, to: window?.to ?? null },
    view: null,
  })
}

function onClear(): void {
  emit("update", {
    live: { ...props.state.live, status: null, category: null, agentId: null, sessionId: null, cursor: null },
    query: { clauses: [], range: { preset: null, from: null, to: null }, sort: null, group: null, view: "all" },
  })
}

function onClearStatus(): void {
  emitQuery(
    { ...props.state.query, clauses: props.state.query.clauses.filter((clause) => clause.type === "text" || clause.field !== "status"), view: null },
    true,
  )
}

function onClearCategory(): void {
  emitQuery(
    { ...props.state.query, clauses: props.state.query.clauses.filter((clause) => clause.type === "text" || clause.field !== "category"), view: null },
    true,
  )
}

function onAgent(value: string | null): void {
  if (value !== props.state.live.agentId) emitLive({ agentId: value })
}

function onSession(value: string | null): void {
  if (value !== props.state.live.sessionId) emitLive({ sessionId: value })
}

function onEmptyAction(kind: "clear" | "widen" | "first-page" | "remove-last"): void {
  if (kind === "first-page") {
    emitLive({ cursor: null })
    return
  }
  if (kind === "widen") {
    onPreset("7d")
    return
  }
  if (kind === "remove-last") {
    onRemoveToken(props.state.query.clauses.length - 1)
    return
  }
  onClear()
}

const emptyVariant = computed<"first-run" | "filtered" | "cursor">(() => {
  if (props.state.live.cursor && allRows.value.length === 0) return "cursor"
  if (allRows.value.length === 0) return "first-run"
  return "filtered"
})

const withoutLast = computed(() =>
  props.state.query.clauses.length === 0
    ? null
    : countWithoutClause(allRows.value, predicates.value, props.state.query, props.state.query.clauses.length - 1),
)

const emptyWindow = computed(() =>
  props.state.query.range.from && props.state.query.range.to
    ? { from: props.state.query.range.from, to: props.state.query.range.to }
    : null,
)

/* Keyboard --------------------------------------------------------------- */

const searchBar = ref<InstanceType<typeof MemoryFilterBar> | null>(null)

useGovernShortcuts({
  keys: {
    j: () => move(1),
    k: () => move(-1),
    enter: () => openSelected(),
    f: () => {
      filtersOpen.value = !filtersOpen.value
    },
  },
  onSearch: () => searchBar.value?.focus(),
  onEscape: () => {
    selectedId.value = null
  },
})

function move(delta: number): void {
  const rows = shownRows.value
  if (rows.length === 0) return
  const index = rows.findIndex((row) => row.id === selectedRowId.value)
  const next = Math.min(rows.length - 1, Math.max(0, (index === -1 ? 0 : index) + delta))
  selectedId.value = rows[next]!.id
}

function openSelected(): void {
  const row = selectedRow.value
  if (!row || !import.meta.client) return
  const active = document.activeElement
  if (active instanceof HTMLElement && active.closest("a, button, input, select, textarea")) return
  void navigateTo(`/memories/${encodeURIComponent(row.id)}?return=${encodeURIComponent(props.returnTo)}`)
}

function onTableSelect(id: string): void {
  selectedId.value = id
  previewOpen.value = true
}

function refresh(): void {
  void Promise.all([memoriesState.refresh(), agentsState.refresh()]).catch(() => undefined)
}

const presetOptions = [
  { value: "15m", label: "Last 15 min" },
  { value: "1h", label: "Last 1 h" },
  { value: "24h", label: "Last 24 h" },
  { value: "7d", label: "Last 7 d" },
  { value: "30d", label: "Last 30 d" },
]

function copyRequestId(): void {
  const id = failure.value?.requestId
  if (!id || !import.meta.client) return
  void navigator.clipboard?.writeText(id)
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Memories"
      state="live"
      :verdict="verdict"
      contract="operator.memories.read.v1"
      scope="Organization"
      :range="range"
      :coverage="coverage"
      :request="failure?.requestId ?? null"
      :notes="HEADER_NOTES"
    >
      <div class="text-sm text-fg-3">Browse what the agents know, by what it says, where it came from, and how it is used.</div>
      <template #actions>
        <button
          type="button"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          :disabled="refreshing"
          @click="refresh"
        >
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshing }" aria-hidden="true" />
          Refresh
        </button>
      </template>
    </ConsolePageHeader>

    <AuthVerdict
      v-if="authStatus"
      :status="authStatus"
      resource="memories"
      contract="operator.memories.read.v1"
      :title="authCopy.title"
      :body="authCopy.body"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </AuthVerdict>

    <template v-else>
      <!-- The filters stay on screen through a failed read: the verdict says the
           filters are kept, so they have to be visible to be kept. -->
      <MemoryFilterBar
        ref="searchBar"
        :state="state.query"
        :filters-open="filtersOpen && !unavailable"
        :panel-id="FILTER_PANEL_IDS.memories"
        :search-text="searchTextOf(state.query)"
        @search="onSearch"
        @submit="onSubmit"
        @remove="onRemoveToken"
        @toggle-filters="filtersOpen = !filtersOpen"
        @group="onGroup"
      />

      <IxSavedViews :views="views" @select="onSavedView" />

      <IxVerdict
        v-if="unavailable"
        tone="unavailable"
        eyebrow="Live operator read"
        title="Could not read memories"
        :body="`${failureDetail} Showing nothing rather than old data. Your filters are kept.`"
        :meta="meta"
      >
        <template #actions>
          <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
          <button v-if="failure?.requestId" type="button" class="ix-button-secondary" @click="copyRequestId">
            Copy request id
          </button>
        </template>
      </IxVerdict>

      <template v-if="!unavailable">
        <IxKpiRow label="Memory counters" wrap>
          <IxKpi
            v-for="kpi in kpis"
            :key="kpi.label"
            :label="kpi.label"
            :value="kpi.value"
            :helper="kpi.helper"
          />
        </IxKpiRow>

        <div
          class="grid min-w-0 gap-4"
          :class="
            filtersOpen
              ? 'grid-cols-[minmax(0,1fr)] wide:grid-cols-[270px_minmax(0,1fr)_470px]'
              : 'grid-cols-[minmax(0,1fr)] wide:grid-cols-[minmax(0,1fr)_470px]'
          "
        >
          <div v-if="filtersOpen" class="min-w-0">
            <MemoryFilterPanel
              :scope="{
                status: state.live.status,
                category: state.live.category,
                agentId: state.live.agentId,
                sessionId: state.live.sessionId,
              }"
              :options="{ agents: memoryAgentFilterOptions(agents, state.live.agentId) }"
              :facets="facets"
              :flags="flags"
              :confidence="confidence"
              :loaded="allRows.length"
              :view-note="viewNote"
              :facet-selection-count="state.query.clauses.length"
              @toggle="onFacetToggle"
              @toggle-flag="onFlagToggle"
              @toggle-confidence="onConfidenceToggle"
              @clear="onClear"
              @agent="onAgent"
              @session="onSession"
              @clear-status="onClearStatus"
              @clear-category="onClearCategory"
            />
          </div>

          <IxPanel title="Memories" :sub="resultText" flush class="min-w-0">
            <template #actions>
              <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
                <span class="sr-only">Time range</span>
                <span aria-hidden="true">Range:</span>
                <select
                  class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
                  aria-label="Time range"
                  :value="state.query.range.preset ?? ''"
                  @change="onPreset(($event.target as HTMLSelectElement).value)"
                >
                  <option value="">All time</option>
                  <option v-for="preset in presetOptions" :key="preset.value" :value="preset.value">{{ preset.label }}</option>
                  <option v-if="state.query.range.preset === 'custom'" value="custom">Custom range</option>
                </select>
              </label>
              <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
                <span class="sr-only">Sort</span>
                <span aria-hidden="true">Sort:</span>
                <select
                  class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
                  aria-label="Sort"
                  :value="sortValue()"
                  @change="onSort(($event.target as HTMLSelectElement).value)"
                >
                  <option v-for="field in MEMORY_SORT_FIELDS" :key="field" :value="`-${field}`">
                    {{ MEMORY_SORT_LABELS[field] }}
                  </option>
                </select>
              </label>
              <MemoryColumnsMenu v-model="columns" />
            </template>

            <div class="flex flex-col">
              <GovernTabBar
                :tabs="segmentTabs"
                :model-value="activeSegment"
                :badges="segmentBadges"
                aria-label="Memory status segments"
                panel-id="memory-results"
                @update:model-value="segment = $event as MemorySegment['id']"
              />

              <div id="memory-results" role="tabpanel" :aria-labelledby="`govern-tab-${activeSegment}`" class="min-w-0">
                <MemoryTable
                  v-if="loading || shownRows.length > 0"
                  :groups="groups"
                  :loading="loading"
                  :columns="columns"
                  :return-to="returnTo"
                  :selected-id="selectedRowId"
                  @select="onTableSelect"
                />
                <div v-else class="p-4">
                  <MemoryEmptyState
                    :variant="emptyVariant"
                    :state="state.query"
                    :without-last="withoutLast"
                    :range-window="emptyWindow"
                    @action="onEmptyAction"
                  />
                </div>
              </div>

              <nav
                v-if="shownRows.length > 0 || state.live.cursor"
                class="flex items-center justify-end gap-2 border-t border-line-subtle px-3 py-2"
                aria-label="Memory pages"
              >
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!state.live.cursor || refreshing"
                  @click="emitLive({ cursor: null })"
                >
                  First page
                </button>
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!pagination?.has_more || !pagination?.next_cursor || refreshing"
                  @click="emitLive({ cursor: pagination?.next_cursor ?? null })"
                >
                  Next page
                </button>
              </nav>
            </div>
          </IxPanel>

          <PreviewDock v-model:open="previewOpen" title="Preview" sub="j / k to move · Enter to open">
            <MemoryPreviewPanel :row="selectedRow" :return-to="returnTo" />
          </PreviewDock>
        </div>
      </template>

      <p class="sr-only" aria-live="polite">
        {{ selectedRow ? `Previewing ${selectedRow.shortId}` : "No memory selected" }}
      </p>
    </template>
  </div>
</template>
