<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue"
import { Eye, RefreshCw } from "@lucide/vue"
import type { LiveExploreQuery } from "~~/shared/operator/explore-query"
import type { PublicOperatorTraceList } from "~~/shared/operator/public"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AuthVerdict from "@/components/console/auth/AuthVerdict.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import ExploreColumnsMenu from "./ExploreColumnsMenu.vue"
import ExplorePreviewPanel from "./ExplorePreviewPanel.vue"
import ExploreRunTable from "./ExploreRunTable.vue"
import RunSeriesChart from "./RunSeriesChart.vue"
import { useConsoleDemo } from "@/composables/useConsoleDemo"
import { applyOperatorResponse, useOperatorAgents } from "@/composables/useOperatorData"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { useSurfaceData } from "@/lib/surface-data"
import { useProposedRunSeries } from "@/lib/run-series"
import { createPredicate, parseQuery, toTokens, type QueryState } from "@/lib/query"
import { DEMO_TRACE_LIST } from "@/lib/console-demo"
import { formatGovernNumber } from "@/lib/govern-format"
import { operatorAuthStatus, operatorErrorMessage, operatorFailureDetail } from "@/lib/operator-error"
import {
  EXPLORE_GROUPS,
  EXPLORE_PREDICATE,
  EXPLORE_QUERY_GRAMMAR,
  EXPLORE_SAVED_VIEWS,
  EXPLORE_SERIES_CONTRACT,
  EXPLORE_SORT_FIELDS,
  EXPLORE_SORT_LABELS,
  EXPLORE_TRACE_LIST_CONTRACT,
  PUBLICATION_LABELS,
  activeExploreView,
  applyExploreView,
  clearExploreFilters,
  exploreFacets,
  exploreHref,
  exploreRequest,
  exploreRunRows,
  groupExploreRows,
  savedExploreView,
  sortExploreRows,
  toggleExploreFacet,
  type ExploreColumnId,
  type ExploreGroup,
  type ExploreSortField,
  type ExploreViewState,
} from "@/lib/explore-view"

/**
 * Explore (board 12).
 *
 * One live read (`operator.trace-list.v1` through the seam, so a failed read
 * renders its refusal and **no rows**), one join (`operator.agents.v1`, because a
 * trace row carries an agent id), and one proposed contract for the chart
 * (`operator.timeseries.read`), which is labelled and never presented as live.
 *
 * Filters, the window, the sort and the grouping live in the URL; this view emits
 * a new state and the page writes it. `j`/`k` move the selection, `Enter` opens the
 * run, `Escape` clears the selection.
 */
const props = defineProps<{ state: ExploreViewState; returnTo: string; urlError: string | null }>()
const emit = defineEmits<{ update: [state: ExploreViewState] }>()

const AGENT_PAGE_QUERY = new URLSearchParams({ limit: "100" })
const agentsState = useOperatorAgents(() => AGENT_PAGE_QUERY)
const agents = computed(() =>
  (agentsState.data.value?.data ?? []).map((agent) => ({ id: agent.id, name: agent.name, slug: agent.slug })),
)
const agentReadFailed = computed(() => Boolean(agentsState.error.value))

/* ------------------------------------------------------------- live read */

const requestQuery = computed(() => exploreRequest(props.state).toString())

/**
 * The failure detail is serialized state, not a local ref: the read runs on the
 * server, so a plain ref would hold the message during SSR and be empty on the
 * first client pass — a hydration mismatch on the very text that explains it.
 */
type ExploreFailure = { status: number | null; message: string; detail: string }
const failure = useState<ExploreFailure | null>("explore-read-failure", () => null)

const requestEvent = useRequestEvent()
const requestFetch = useRequestFetch()

async function readTraces(): Promise<PublicOperatorTraceList> {
  if (props.urlError) throw new Error(props.urlError)
  const path = `/api/operator/traces${requestQuery.value ? `?${requestQuery.value}` : ""}`
  failure.value = null
  try {
    if (!requestEvent) return (await requestFetch(path)) as PublicOperatorTraceList
    const response = await requestEvent.fetch(path)
    return await applyOperatorResponse<PublicOperatorTraceList>(response, (cookie) =>
      requestEvent.node.res.appendHeader("set-cookie", cookie),
    )
  } catch (error) {
    failure.value = {
      status: (error as { statusCode?: number; status?: number }).statusCode ?? (error as { status?: number }).status ?? null,
      message: operatorErrorMessage(error) ?? "",
      detail: operatorFailureDetail(error),
    }
    throw error
  }
}

const traces = useSurfaceData<PublicOperatorTraceList>({
  surfaceKey: "explore",
  cacheKey: "explore-index",
  readLive: readTraces,
  // The surface is live: there is no fixture to fall back to, and the seam never
  // asks for one. A throwing factory keeps that claim in the type system.
  fixture: () => {
    throw new Error("The Explore surface is live; there is no fixture fallback.")
  },
})

watch(requestQuery, () => void traces.refresh())
watch(
  () => props.urlError,
  () => void traces.refresh(),
)

const demo = useConsoleDemo()
const demoActive = computed(() => demo.value && traces.data === null && !props.urlError)
/** A development build fills the gap with the labelled fixture; production never enables it. */
const page = computed(() => traces.data ?? (demoActive.value ? DEMO_TRACE_LIST : null))

const loading = computed(() => !demoActive.value && traces.pending && traces.data === null)
const refreshing = computed(() => traces.pending && traces.data !== null)
const unavailable = computed(() => !demoActive.value && traces.status === "unavailable" && !props.urlError)
const authStatus = computed(() => operatorAuthStatus(failure.value))

/**
 * The refusal sentence this page has always shown. `AuthVerdict` owns the block,
 * the tone, the contract line and the 401/403 remedy; only the page's own
 * wording is passed in, so no page re-implements the refusal to keep its copy.
 */
const authCopy = computed(() =>
  authStatus.value === 403
    ? {
        title: "This session cannot read the trace list",
        body: "The signed-in session lacks the trace-read grant. Signing in again does not grant it; an owner has to change the role.",
      }
    : {
        title: "An operator session is required to read runs",
        body: "Sign in with a session that can read this organization. No rows are substituted.",
      },
)

const requestText = computed(() => {
  const meta = failure.value
  const status = meta?.status ? `${meta.status} ` : ""
  return `${EXPLORE_TRACE_LIST_CONTRACT} · ${status}${meta?.message || meta?.detail || "the read did not resolve"}`
})

/* ---------------------------------------------------------------- series */

const series = useProposedRunSeries({ cacheKey: "explore-runs-series", surfaceKey: "explore" })

/* ----------------------------------------------------------------- rows */

const items = computed(() => page.value?.items ?? [])
const rows = computed(() => exploreRunRows(items.value, agents.value))

const predicate = computed(() => createPredicate<unknown>(props.state.query, EXPLORE_PREDICATE))

const inWindow = computed(() => {
  const from = props.state.query.range.from ? Date.parse(props.state.query.range.from) : Number.NEGATIVE_INFINITY
  const to = props.state.query.range.to ? Date.parse(props.state.query.range.to) : Number.POSITIVE_INFINITY
  if (from === Number.NEGATIVE_INFINITY && to === Number.POSITIVE_INFINITY) return rows.value
  return rows.value.filter((row) => {
    const at = Date.parse(row.startedAt)
    return Number.isFinite(at) && at >= from && at < to
  })
})

const filtered = computed(() => inWindow.value.filter((row) => predicate.value(row)))
const sorted = computed(() => sortExploreRows(filtered.value, props.state.query.sort))
const groups = computed(() => groupExploreRows(sorted.value, props.state.query.group))
const shown = computed(() => groups.value.flatMap((group) => group.rows))

const matched = computed(() => page.value?.matched_count ?? null)
const returned = computed(() => page.value?.returned_count ?? items.value.length)

const resultText = computed(() => {
  if (loading.value) return "Reading the page…"
  const local = formatGovernNumber(shown.value.length)
  if (matched.value === null) return `${local} of ${formatGovernNumber(returned.value)} on this page match`
  return `${local} of ${formatGovernNumber(matched.value)} match`
})

const facets = computed(() => exploreFacets(rows.value))
const tokens = computed(() => toTokens(props.state.query))
const activeView = computed(() => activeExploreView(props.state))
const views = computed(() =>
  EXPLORE_SAVED_VIEWS.map((view) => ({ id: view.id, label: view.label, active: view.id === activeView.value })),
)

const facetSelection = computed(() => {
  const selected = new Set<string>()
  for (const clause of props.state.query.clauses) {
    if (clause.type === "filter" && !clause.negated) selected.add(`${clause.field}:${clause.value}`)
  }
  return selected
})

function facetValues() {
  return facets.value.filter((facet) => facet.values.length > 0).map((facet) => ({
    field: facet.field,
    label: facet.label,
    bars: true,
    values: facet.values.map((value) => ({
      value: value.value,
      label: value.label,
      count: value.count,
      selected: facetSelection.value.has(`${facet.field}:${value.value}`),
    })),
  }))
}

/* -------------------------------------------------------------- actions */

function commit(next: { live?: Partial<LiveExploreQuery>; query?: QueryState }): void {
  emit("update", {
    live: { ...props.state.live, cursor: null, ...(next.live ?? {}) },
    query: next.query ?? props.state.query,
  })
}

function commitQuery(query: QueryState, resetCursor = true): void {
  emit("update", {
    live: { ...props.state.live, cursor: resetCursor ? null : props.state.live.cursor },
    query,
  })
}

function onSubmit(text: string): void {
  const parsed = parseQuery(text)
  commitQuery({
    ...props.state.query,
    clauses: [...props.state.query.clauses, ...parsed.state.clauses],
    view: null,
  })
}

function onRemoveToken(index: number): void {
  commitQuery({ ...props.state.query, clauses: props.state.query.clauses.filter((_, cursor) => cursor !== index), view: null })
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  commitQuery(toggleExploreFacet(props.state.query, field, value, selected))
}

function onSavedView(id: string): void {
  const view = savedExploreView(id)
  if (view) emit("update", applyExploreView(props.state, view))
}

function onGroup(value: string): void {
  commitQuery({ ...props.state.query, group: value === "" ? null : (value as ExploreGroup), view: null }, false)
}

function onSort(value: string): void {
  const [field, direction] = value.startsWith("-") ? [value.slice(1), "desc"] : [value, "asc"]
  if (!(EXPLORE_SORT_FIELDS as string[]).includes(field!)) return
  commitQuery({ ...props.state.query, sort: { field, direction: direction as "asc" | "desc" }, view: null }, false)
}

function sortValue(): string {
  const sort = props.state.query.sort
  if (!sort) return "-at"
  return `${sort.direction === "desc" ? "-" : ""}${sort.field}`
}

function onBrush(window: { from: string; to: string }): void {
  commitQuery({ ...props.state.query, range: { preset: "custom", from: window.from, to: window.to }, view: null })
}

function toUtcInput(value: string | null): string {
  if (!value) return ""
  const time = Date.parse(value)
  return Number.isFinite(time) ? new Date(time).toISOString().slice(0, 16) : ""
}

function clearRange(): void {
  commitQuery({ ...props.state.query, range: { preset: null, from: null, to: null }, view: null })
}

function onRangeInput(key: "from" | "to", value: string): void {
  const iso = value === "" ? null : `${value.length === 16 ? `${value}:00` : value}.000Z`
  commitQuery({
    ...props.state.query,
    range: {
      preset: "custom",
      from: key === "from" ? iso : props.state.query.range.from,
      to: key === "to" ? iso : props.state.query.range.to,
    },
    view: null,
  })
}

function onClear(): void {
  emit("update", { live: { ...props.state.live, cursor: null }, query: clearExploreFilters(props.state.query) })
}

function clearRequestFilters(): void {
  emit("update", {
    live: {
      ...props.state.live,
      cursor: null,
      trace_id: null,
      run_id: null,
      session_id: null,
      request_id: null,
      error_code: null,
      capture_mode: null,
    },
    query: props.state.query,
  })
}

function refresh(): void {
  void Promise.all([traces.refresh(), agentsState.refresh()]).catch(() => undefined)
}

function copyCurrentLink(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(`${window.location.origin}${exploreHref(props.state)}`)
}

/* ------------------------------------------------------------ selection */

const selectedId = ref<string | null>(null)
// Derived, not watched: the first row is the default selection so the server and
// the hydrated client render the same preview on the first pass.
const selectedRowId = computed(() => {
  const rows = shown.value
  if (rows.length === 0) return null
  return rows.some((row) => row.id === selectedId.value) ? selectedId.value : rows[0]!.id
})
const selectedRow = computed(() => shown.value.find((row) => row.id === selectedRowId.value) ?? null)

const filtersOpen = ref(true)
const previewOpen = ref(false)
onMounted(() => {
  if (import.meta.client && window.innerWidth < 1024) filtersOpen.value = false
})

const columns = ref<ExploreColumnId[]>(["model", "recall", "tools"])

function move(delta: number): void {
  const rows = shown.value
  if (rows.length === 0) return
  const index = rows.findIndex((row) => row.id === selectedRowId.value)
  const next = Math.min(rows.length - 1, Math.max(0, (index === -1 ? 0 : index) + delta))
  selectedId.value = rows[next]!.id
  previewOpen.value = true
}

function openSelected(): void {
  const row = selectedRow.value
  if (!row || !import.meta.client) return
  const active = document.activeElement
  if (active instanceof HTMLElement && active.closest("a, button, input, select, textarea")) return
  void navigateTo(`/explore/r/${encodeURIComponent(row.id)}?return=${encodeURIComponent(props.returnTo)}`)
}

const searchBar = ref<InstanceType<typeof IxQueryBar> | null>(null)

const { helpOpen } = useGovernShortcuts({
  keys: {
    j: () => move(1),
    k: () => move(-1),
    enter: openSelected,
    f: () => {
      filtersOpen.value = !filtersOpen.value
    },
    y: copyCurrentLink,
  },
  onSearch: () => searchBar.value?.focus(),
  onEscape: () => {
    selectedId.value = null
  },
})

/* --------------------------------------------------------------- states */

const emptyWindow = computed(() =>
  props.state.query.range.from && props.state.query.range.to
    ? { from: props.state.query.range.from, to: props.state.query.range.to }
    : null,
)

const withoutLast = computed(() => {
  const clauses = props.state.query.clauses
  if (clauses.length === 0) return null
  const partial = { ...props.state.query, clauses: clauses.slice(0, -1) }
  return rows.value.filter(createPredicate<unknown>(partial, EXPLORE_PREDICATE)).length
})

const requestFilters = computed(() => {
  const live = props.state.live
  const entries: Array<{ key: string; label: string; value: string }> = []
  if (live.trace_id) entries.push({ key: "trace_id", label: "trace", value: live.trace_id })
  if (live.run_id) entries.push({ key: "run_id", label: "run", value: live.run_id })
  if (live.session_id) entries.push({ key: "session_id", label: "session", value: live.session_id })
  if (live.request_id) entries.push({ key: "request_id", label: "request", value: live.request_id })
  if (live.error_code) entries.push({ key: "error_code", label: "error", value: live.error_code })
  if (live.capture_mode) entries.push({ key: "capture_mode", label: "capture", value: live.capture_mode })
  return entries
})

const headerState = computed<"live" | "partial" | "illustrative">(() =>
  demoActive.value ? "illustrative" : unavailable.value || props.urlError ? "partial" : page.value ? "live" : "partial",
)

const verdictText = computed(() => {
  if (props.urlError) return "Query refused before it was sent"
  if (authStatus.value === 401) return "An operator session is required to read runs"
  if (authStatus.value === 403) return "This session cannot read the trace list"
  if (unavailable.value) return "Trace metadata unavailable"
  if (loading.value) return "Reading trace metadata"
  return `${shown.value.length} of ${formatGovernNumber(matched.value ?? returned.value)} runs shown · ${EXPLORE_QUERY_GRAMMAR}`
})

const notes = [
  {
    lead: "This page reads metadata, never content.",
    body: "Spans, prompts, completions and retrieved memories are not part of operator.trace-list.v1. Model, recall and tool columns are marked not exposed, and the run page is where the served span payload is read.",
  },
  {
    lead: "The chart is a proposed contract.",
    body: `No route serves runs per bucket, so the chart renders the proposed timeseries contract and every panel that would need the window aggregate names ${EXPLORE_SERIES_CONTRACT}.`,
  },
  {
    lead: "Facets count the page that was read.",
    body: "A facet is built from the rows on this page and the panel says so. The list reports a matched total only when the source supplies one; a truncated page without it is labelled as a page.",
  },
]

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "/", label: "Focus the query bar" },
      { keys: "j / k", label: "Move between runs" },
      { keys: "Enter", label: "Open the selected run" },
      { keys: "Esc", label: "Clear the selection" },
      { keys: "f", label: "Show or hide the facets" },
      { keys: "y", label: "Copy a link to this query" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]

</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Explore"
      :state="headerState"
      :observed="page?.observed_at ?? null"
      scope="Current organization · metadata read"
      :contract="EXPLORE_TRACE_LIST_CONTRACT"
      :verdict="verdictText"
      :range="page ? `${formatGovernNumber(returned)} rows read in one page` : 'No page read'"
      :request="null"
      :notes="notes"
    >
      <p class="text-sm leading-5 text-fg-3">Why did this run behave the way it did?</p>
      <template #actions>
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" @click="copyCurrentLink">
          Copy link
        </button>
        <button
          type="button"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          :disabled="refreshing"
          @click="refresh"
        >
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshing }" aria-hidden="true" />
          Re-read
        </button>
      </template>
    </ConsolePageHeader>

    <div v-if="urlError" role="alert" class="rounded-lg border border-crit/40 bg-crit-tint/50 px-3 py-2 text-xs leading-5 text-crit">
      <p class="font-medium">Invalid query: {{ urlError }}</p>
      <p class="mt-1 text-fg-2">Nothing was fetched. The query language is closed, so an unknown field is refused instead of widening the search.</p>
    </div>

    <AuthVerdict
      v-else-if="authStatus"
      :status="authStatus"
      resource="runs"
      :contract="EXPLORE_TRACE_LIST_CONTRACT"
      :title="authCopy.title"
      :body="authCopy.body"
    />

    <template v-else>
      <IxQueryBar
        ref="searchBar"
        :tokens="tokens"
        label="Trace query"
        placeholder="status:error evidence:partial agent:support-concierge duration:>5s"
        @submit="onSubmit"
        @remove="onRemoveToken"
      >
        <template #actions>
          <button v-if="props.state.query.clauses.length > 0" type="button" class="ix-button-secondary h-7 px-2 text-xs" @click="onClear">
            Clear
          </button>
          <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
            <span class="text-fg-3">Group by</span>
            <select
              class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
              aria-label="Group by"
              :value="props.state.query.group ?? ''"
              @change="onGroup(($event.target as HTMLSelectElement).value)"
            >
              <option value="">none</option>
              <option v-for="group in EXPLORE_GROUPS" :key="group.id" :value="group.id">{{ group.label }}</option>
            </select>
          </label>
        </template>
      </IxQueryBar>

      <div class="flex flex-wrap items-center gap-2">
        <IxSavedViews :views="views" @select="onSavedView" />
        <span v-if="requestFilters.length > 0" class="flex flex-wrap items-center gap-1.5">
          <span class="font-mono text-[0.6875rem] text-fg-3">request:</span>
          <span
            v-for="filter in requestFilters"
            :key="filter.key"
            class="inline-flex items-center gap-1 rounded border border-line-subtle bg-surface px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-2"
            :title="`${filter.key}=${filter.value}`"
          >
            {{ filter.label }}:{{ filter.value.length > 12 ? `${filter.value.slice(0, 12)}…` : filter.value }}
          </span>
          <button type="button" class="text-[0.6875rem] text-fg-3 underline hover:text-fg-1" @click="clearRequestFilters">
            clear request filters
          </button>
        </span>
      </div>

      <IxVerdict
        v-if="unavailable"
        tone="unavailable"
        eyebrow="Live operator read"
        title="Trace metadata unavailable"
        :body="`${failure?.message || failure?.detail || 'The read did not resolve.'} Showing nothing rather than old data. Your filters are kept.`"
        :meta="requestText"
      >
        <template #actions>
          <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
          <button v-if="failure?.status" type="button" class="ix-button-secondary" @click="copyCurrentLink">Copy link</button>
        </template>
      </IxVerdict>

      <IxPanel title="Runs over time" sub="drag to set the time range" flush>
        <template #actions>
          <IxBadge tone="neutral" dashed>Proposed contract · runs</IxBadge>
        </template>
        <div class="flex flex-col gap-3 px-4 py-3">
          <RunSeriesChart
            :series="series.data"
            label="Runs over time"
            :height="140"
            :from="props.state.query.range.from"
            :to="props.state.query.range.to"
            brushable
            @brush="onBrush"
          />
          <div class="flex flex-wrap items-end gap-3">
            <label class="flex flex-col gap-1">
              <span class="ix-label">From (UTC)</span>
              <input
                type="datetime-local"
                class="ix-input h-8 text-xs"
                :value="toUtcInput(props.state.query.range.from)"
                @change="onRangeInput('from', ($event.target as HTMLInputElement).value)"
              >
            </label>
            <label class="flex flex-col gap-1">
              <span class="ix-label">To (UTC)</span>
              <input
                type="datetime-local"
                class="ix-input h-8 text-xs"
                :value="toUtcInput(props.state.query.range.to)"
                @change="onRangeInput('to', ($event.target as HTMLInputElement).value)"
              >
            </label>
            <button
              v-if="props.state.query.range.from || props.state.query.range.to || props.state.query.range.preset"
              type="button"
              class="ix-button-secondary h-8 px-2.5 text-xs"
              @click="clearRange"
            >
              Clear range
            </button>
            <p class="ml-auto max-w-[46ch] text-[0.6875rem] leading-4 text-fg-3">
              The window is sent as started_after / started_before and is applied to the rows again here, so the list
              cannot show a run outside the range the chart claims.
            </p>
          </div>
          <IxNotExposed
            v-if="series.data.endsAt"
            label="Runs over time"
            :reason="`data ends ${series.data.endsAt}; the last bucket is still open`"
            :source="EXPLORE_SERIES_CONTRACT"
          />
          <IxNotExposed
            v-else
            label="Window run counts"
            reason="the chart renders the proposed series; no served aggregate exists"
            :source="EXPLORE_SERIES_CONTRACT"
          />
        </div>
      </IxPanel>

      <div
        class="grid min-w-0 gap-4"
        :class="
          filtersOpen
            ? 'xl:grid-cols-[280px_minmax(0,1fr)] 2xl:grid-cols-[280px_minmax(0,1fr)_560px]'
            : '2xl:grid-cols-[minmax(0,1fr)_560px]'
        "
      >
        <IxFacetPanel
          v-if="filtersOpen"
          :facets="facetValues()"
          :local-count="rows.length"
          :local-note="`Filtered locally · ${formatGovernNumber(rows.length)} loaded`"
          @toggle="onFacetToggle"
          @clear="onClear"
        >
          <div class="px-4 pb-4">
            <p class="border-t border-line-subtle pt-2 text-[0.6875rem] leading-4 text-fg-3">
              Model and directive facets are not offered: neither field is in
              <span class="font-mono">operator.trace-list.v1</span>, so a count would be invented.
            </p>
          </div>
        </IxFacetPanel>

        <IxPanel v-if="!unavailable" title="Runs" :sub="resultText" flush class="min-w-0">
          <template #actions>
            <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
              <span class="sr-only">Sort</span>
              <select
                class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
                aria-label="Sort"
                :value="sortValue()"
                @change="onSort(($event.target as HTMLSelectElement).value)"
              >
                <option v-for="field in EXPLORE_SORT_FIELDS" :key="field" :value="field === 'agent' ? field : `-${field}`">
                  {{ EXPLORE_SORT_LABELS[field as ExploreSortField] }}
                </option>
              </select>
            </label>
            <ExploreColumnsMenu v-model="columns" />
            <button
              type="button"
              class="ix-button-secondary inline-flex h-7 items-center gap-1.5 px-2 text-xs 2xl:hidden"
              :aria-expanded="previewOpen"
              aria-controls="run-preview"
              @click="previewOpen = !previewOpen"
            >
              <Eye :size="13" :stroke-width="2" aria-hidden="true" />
              Preview
            </button>
          </template>

          <div class="flex flex-col">
            <div v-if="columns.length > 0 || agentReadFailed" class="border-b border-line-subtle px-4 py-2">
              <IxNotExposed
                v-if="columns.length > 0"
                label="Model, recall and tools"
                reason="not in operator.trace-list.v1; the run page reads the served payload"
                source="operator.trace-list.v1"
              />
              <p v-if="agentReadFailed" class="mt-1.5 text-[0.6875rem] leading-4 text-warn">
                The agent page did not resolve, so the Agent column shows the id each run carries.
              </p>
            </div>

            <ExploreRunTable
              v-if="loading || shown.length > 0"
              :groups="groups"
              :loading="loading"
              :columns="columns"
              :selected-id="selectedRowId"
              @select="selectedId = $event"
              @open="openSelected"
            />

            <div v-else-if="!unavailable" class="flex flex-col gap-3 px-4 py-8">
              <p class="text-sm font-medium text-fg-1">{{ shown.length === 0 && rows.length > 0 ? "0 runs match these filters" : "No runs in this range" }}</p>
              <div class="flex flex-wrap items-center gap-1.5">
                <span
                  v-for="token in tokens"
                  :key="`${token.field}-${token.value}`"
                  class="inline-flex items-center gap-1 rounded border border-line bg-surface px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-2"
                >
                  <span class="text-fg-3">{{ token.field }}</span>{{ token.value }}
                </span>
              </div>
              <p class="text-xs leading-5 text-fg-2">
                <template v-if="withoutLast !== null && props.state.query.clauses.length > 0">
                  Removing <span class="font-mono">{{ tokens[tokens.length - 1]?.field }}:{{ tokens[tokens.length - 1]?.value }}</span>
                  leaves {{ formatGovernNumber(withoutLast) }} row{{ withoutLast === 1 ? "" : "s" }} on this page.
                </template>
                <template v-else-if="emptyWindow">
                  The range {{ emptyWindow.from }} → {{ emptyWindow.to }} UTC returned nothing. Widen it, or clear it.
                </template>
                <template v-else>
                  An empty page is a valid answer: nothing matched inside this organization, and the read did not fail.
                </template>
              </p>
              <div class="flex flex-wrap items-center gap-2">
                <button type="button" class="ix-button-secondary h-8 px-2.5 text-xs" @click="onClear">Clear all filters</button>
                <button
                  v-if="props.state.query.range.from || props.state.query.range.to"
                  type="button"
                  class="ix-button-secondary h-8 px-2.5 text-xs"
                  @click="clearRange"
                >
                  Clear range
                </button>
                <NuxtLink to="/platform?tab=pipeline" class="ix-button-secondary inline-flex h-8 items-center px-2.5 text-xs">
                  Open Platform
                </NuxtLink>
              </div>
            </div>

            <nav v-if="shown.length > 0 || props.state.live.cursor" class="flex items-center justify-between gap-2 border-t border-line-subtle px-3 py-2" aria-label="Run pages">
              <p class="text-[0.6875rem] leading-4 text-fg-3">
                <template v-if="page?.truncated">
                  This contract pages by cursor and reports {{ matched === null ? "no total" : `${formatGovernNumber(matched)} matched` }};
                  the count beyond this page is {{ matched === null ? "unknown" : "not shown" }}.
                </template>
                <template v-else>Every matched run is on this page.</template>
              </p>
              <span class="flex items-center gap-2">
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!props.state.live.cursor || refreshing"
                  @click="commit({ live: { cursor: null } })"
                >
                  First page
                </button>
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!page?.next_cursor || !page?.truncated || refreshing"
                  @click="commit({ live: { cursor: page?.next_cursor ?? null } })"
                >
                  Next page
                </button>
              </span>
            </nav>
          </div>
        </IxPanel>

        <IxPanel
          id="run-preview"
          title="Preview"
          sub="j / k to move · Enter to open"
          class="min-w-0"
          :class="previewOpen ? 'col-span-full block 2xl:col-span-1' : 'hidden 2xl:block'"
        >
          <ExplorePreviewPanel :row="selectedRow" :return-to="returnTo" />
        </IxPanel>
      </div>

      <p class="text-[0.6875rem] leading-4 text-fg-3">
        Capture completeness and publication are separate axes: a
        {{ PUBLICATION_LABELS.published.toLowerCase() }} evidence row does not make a capture complete, and a complete
        capture does not prove the row published.
      </p>
    </template>

    <p class="sr-only" aria-live="polite">{{ shown.length }} runs match the current filters.</p>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
