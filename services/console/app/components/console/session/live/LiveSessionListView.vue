<script setup lang="ts">
import { computed, ref, watch } from "vue"
import { Eye, RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AuthVerdict from "@/components/console/auth/AuthVerdict.vue"
import GovernTabBar from "@/components/console/govern/primitives/GovernTabBar.vue"
import SessionColumnsMenu from "./SessionColumnsMenu.vue"
import SessionFilterPanel from "./SessionFilterPanel.vue"
import SessionTable from "./SessionTable.vue"
import SessionEmptyState from "@/components/console/session/list/SessionEmptyState.vue"
import SessionFilterBar from "@/components/console/session/list/SessionFilterBar.vue"
import SessionOverTimeChart from "@/components/console/session/list/SessionOverTimeChart.vue"
import SessionPreviewPanel from "@/components/console/session/list/SessionPreviewPanel.vue"
import PreviewDock from "@/components/console/preview/PreviewDock.vue"
import { useCapturePolicy } from "@/composables/useCapturePolicy"
import { useSurfaceData } from "@/lib/surface-data"
import { applyOperatorResponse, useOperatorAgents } from "@/composables/useOperatorData"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { parseQuery, type QueryClause, type QueryState } from "@/lib/query"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import { agentFilterOptions, type SessionColumnId, type SessionSegment } from "@/lib/session-list"
import {
  activeSavedView,
  buildSessionFacets,
  buildSessionRows,
  countWithoutClause,
  facetSelection,
  filterSessionRowsByQuery,
  groupSessionRows,
  latencyFacet,
  savedViewById,
  searchTextOf,
  SESSION_SAVED_VIEWS,
  SESSION_SORT_FIELDS,
  SESSION_SORT_LABELS,
  setSearchText,
  sortSessionRows,
  toggleFacetValue,
  toggleLatencyBucket,
  toggleMemoryActivity,
  type SessionLatencyBucket,
  type SessionMemoryActivity,
  type SessionRangePreset,
  type SessionRow,
  type SessionsViewState,
} from "@/lib/session-view"
import {
  contentBySession,
  presetWindow,
  rangeLabel,
  sessionSeries,
  useProposedConversation,
  useProposedTimeseries,
} from "@/lib/session-content"
import { describeSessionReadFailure, failureMeta, type SessionReadFailure } from "@/lib/session-read"
import { formatGovernNumber } from "@/lib/govern-format"
import { serializeLiveSessionQuery } from "~~/shared/operator/session-query"
import type { PublicOperatorSessionRecordPage } from "~~/shared/operator/public"

/**
 * The Sessions index (board 14, with boards 03/04/05 behaviour).
 *
 * Reads:
 * - `operator.sessions.read.v1` through `useSurfaceData` on the live `sessions`
 *   surface: a failed read renders the error verdict and **no rows**, so nothing
 *   downstream can fall back to a fixture.
 * - the agents page, for the Agent column join (the API has no agents-by-id read).
 * - the proposed conversation and timeseries contracts through the seam, marked
 *   "Proposed contract" wherever they are shown.
 *
 * State: the page owns the URL (`pages/sessions/index.vue`); this view emits a new
 * `SessionsViewState` for every edit. Request-scoped fields reset the cursor;
 * page-scoped filters do not, because they do not change what was read.
 */
const props = defineProps<{ state: SessionsViewState; returnTo: string }>()
const emit = defineEmits<{ update: [state: SessionsViewState] }>()

const HEADER_NOTES = [
  {
    lead: "Counts describe this page, not the organization.",
    body: "Segment counts cover the rows loaded on this page. The API returns no organization total, so none is claimed.",
  },
  {
    lead: "What this contract does not carry.",
    body: "Message content, hashes, and provider request ids are not part of this contract and are not shown.",
  },
  {
    lead: "Where the conversation cells come from.",
    body: "Titles, snippets, tool names and recall counts render a proposed conversation contract (v2-contracts/conversation). They are marked proposed on every row, and no served route carries them.",
  },
]

/** The API's page cap. The join cannot see agents outside this page. */
const AGENT_PAGE_QUERY = new URLSearchParams({ limit: "100" })

// The read takes only the four fields operator.sessions.read.v1 accepts. The
// query-language parameters stay in the address bar and filter this page; sending
// them upstream would be a request the API answers with a validation error.
const params = computed(() => serializeLiveSessionQuery(props.state.live).toString())
const failure = useState<SessionReadFailure | null>("sessions-read-failure", () => null)
const requestEvent = useRequestEvent()
const requestFetch = useRequestFetch()

async function readSessions(): Promise<PublicOperatorSessionRecordPage> {
  const path = `/api/operator/sessions?${params.value}`
  try {
    if (!requestEvent) {
      return (await requestFetch(path)) as PublicOperatorSessionRecordPage
    }
    const response = await requestEvent.fetch(path)
    return await applyOperatorResponse<PublicOperatorSessionRecordPage>(response, (cookie) =>
      requestEvent.node.res.appendHeader("set-cookie", cookie),
    )
  } catch (error) {
    failure.value = describeSessionReadFailure(error)
    throw error
  }
}

const sessions = useSurfaceData<PublicOperatorSessionRecordPage>({
  surfaceKey: "sessions",
  cacheKey: "sessions-index",
  readLive: readSessions,
  // The surface is live: there is no fixture to fall back to, and the seam never
  // asks for one. A throwing factory keeps that claim in the type system.
  fixture: () => {
    throw new Error("The sessions surface is live; there is no fixture fallback.")
  },
})

watch(params, () => {
  void sessions.refresh()
})

const agentsState = useOperatorAgents(() => AGENT_PAGE_QUERY)

const agents = computed(() => agentsState.data.value?.data ?? [])
const agentReadFailed = computed(() => Boolean(agentsState.error.value))
const sessionRows = computed(() => sessions.data?.data ?? [])

const capture = useCapturePolicy()
const orgDefaultMode = computed<"full_content" | "metadata_only">(
  () => capture.state.value?.org_default ?? "metadata_only",
)
const agentOverrides = computed(() => capture.state.value?.agent_overrides ?? {})
const contentChip = computed(() => {
  const state = capture.state.value
  if (!state) return "content: unavailable"
  const mode = state.org_default === "full_content" ? "full" : "metadata only"
  return `content: ${mode}${state.reveal_audited ? " · audited" : ""}`
})

const conversation = useProposedConversation()
const timeseries = useProposedTimeseries()
const contentBySessionId = computed(() => contentBySession(conversation.data))

const built = computed(() =>
  buildSessionRows(
    sessionRows.value,
    agents.value,
    contentBySessionId.value,
    orgDefaultMode.value,
    agentOverrides.value,
    agentReadFailed.value,
  ),
)
const allRows = computed(() => built.value.rows)
const predicates = computed(() => built.value.predicates)

const loading = computed(() => sessions.pending && sessions.data === null)
const refreshing = computed(() => sessions.pending && sessions.data !== null)
const unavailable = computed(() => sessions.status === "unavailable")
const authStatus = computed(() =>
  failure.value?.status === 401 || failure.value?.status === 403 ? failure.value.status : null,
)
const failureDetail = computed(
  () => failure.value?.message ?? "The operator API did not return a verified snapshot.",
)
const meta = computed(() => failureMeta(failure.value))

/**
 * The refusal sentence this page has always shown. `AuthVerdict` owns the block,
 * the tone, the contract line and the 401/403 remedy; only the page's own
 * wording is passed in, so no page re-implements the refusal to keep its copy.
 */
const authCopy = computed(() =>
  authStatus.value === 403
    ? {
        title: "This session cannot read the session index",
        body: "The signed-in session lacks the operator.sessions.read.v1 grant. Signing in again does not grant it; an owner has to change the role.",
      }
    : {
        title: "An operator session is required to read sessions",
        body: "Sign in with a session that can read this organization. No fixture rows are substituted.",
      },
)

const filtered = computed(() => filterSessionRowsByQuery(allRows.value, predicates.value, props.state.query))
const segments = computed(() => sessionSegmentsOf(filtered.value))

function sessionSegmentsOf(rows: SessionRow[]): SessionSegment[] {
  const counts = new Map<string, number>()
  for (const row of rows) counts.set(row.status, (counts.get(row.status) ?? 0) + 1)
  const list: SessionSegment[] = [{ id: "all", label: "All sessions", count: rows.length }]
  for (const status of ["active", "completed", "abandoned", "error"] as const) {
    const count = counts.get(status) ?? 0
    if (count > 0) {
      const label = status === "error" ? "Errored" : status === "completed" ? "Completed" : status === "active" ? "Active" : "Abandoned"
      list.push({ id: status, label, count })
    }
  }
  return list
}

const segment = ref<SessionSegment["id"]>("all")
const activeSegment = computed<SessionSegment["id"]>(() =>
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
const sorted = computed(() => sortSessionRows(visible.value, props.state.query.sort))
const groups = computed(() => groupSessionRows(sorted.value, props.state.query.group))
const shownRows = computed(() => groups.value.flatMap((group) => group.rows))

const facets = computed(() => buildSessionFacets(allRows.value, predicates.value, props.state.query))
const latency = computed(() => latencyFacet(allRows.value, predicates.value, props.state.query))

const activeView = computed(() => {
  const declared = activeSavedView(props.state.query)
  if (declared) return declared
  return props.state.query.clauses.length === 0 ? "all" : null
})
const views = computed(() =>
  SESSION_SAVED_VIEWS.map((view) => ({ id: view.id, label: view.label, active: view.id === activeView.value })),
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

const previewOpen = ref(false)
// Board 94: the facet panel decides its own container (inline at 1536, a
// popover at 1280, a sheet below), so the page keeps the slot open at every
// width. Closing it here would leave the sheet with no entry point on a phone,
// where the toolbar toggle is the only other control.
const filtersOpen = ref(true)
const columns = ref<SessionColumnId[]>(["extraction", "tokens"])

const resultText = computed(() => {
  if (loading.value) return "Reading the page…"
  return `${formatGovernNumber(shownRows.value.length)} of ${formatGovernNumber(allRows.value.length)} match`
})

/**
 * Board 05: a count is a claim about a read that resolved.
 *
 * On a failed read the disclosure said "0 rows in one cursor page", which reads as
 * "the page was read and held nothing" — the opposite of what happened. With no
 * coverage sentence the disclosure makes no claim at all; the verdict above it
 * says the read did not return.
 */
const coverage = computed(() => {
  if (loading.value) return "Reading live data"
  if (unavailable.value || authStatus.value !== null) return ""
  return `${allRows.value.length} rows in one cursor page`
})

const verdict = computed(() => {
  if (loading.value) return "Reading the session index…"
  if (authStatus.value === 401) return "An operator session is required to read sessions"
  if (authStatus.value === 403) return "This session cannot read the session index"
  if (unavailable.value) return "Could not read sessions"
  return `${shownRows.value.length} of ${allRows.value.length} sessions on this page shown`
})

const range = computed(() => rangeLabel(props.state.query.range))
const latestActivity = computed(() => {
  const times = allRows.value.map((row) => Date.parse(row.activityAt)).filter((value) => Number.isFinite(value))
  return times.length === 0 ? null : new Date(Math.max(...times)).toISOString()
})
const series = computed(() => sessionSeries(timeseries.data))
/**
 * Whether any loaded row falls inside the proposed chart window. The chart is
 * fixture-backed and the list is live, so the two can describe different days;
 * brushing still applies the chart window to the list, and this flag makes the
 * consequence visible before the reader drags.
 */
const chartOverlapsRows = computed(() => {
  const from = Date.parse(series.value.from)
  const to = Date.parse(series.value.to)
  if (!Number.isFinite(from) || !Number.isFinite(to)) return true
  return allRows.value.some((row) => {
    const at = Date.parse(row.activityAt)
    return Number.isFinite(at) && at >= from && at <= to
  })
})

/* Actions ---------------------------------------------------------------- */

function emitQuery(next: QueryState, resetCursor = false): void {
  const statuses = facetSelection(next, "status").filter(
    (value): value is "active" | "completed" | "abandoned" | "error" =>
      value === "active" || value === "completed" || value === "abandoned" || value === "error",
  )
  const live = {
    ...props.state.live,
    status: statuses.length === 1 ? statuses[0]! : null,
    cursor: resetCursor ? null : props.state.live.cursor,
  }
  emit("update", { live, query: next })
}

function emitLive(patch: Partial<SessionsViewState["live"]>): void {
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
  emitQuery(view.apply(props.state.query))
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  emitQuery(toggleFacetValue(props.state.query, field, value, selected))
}

function onMemoryToggle(value: SessionMemoryActivity): void {
  emitQuery(toggleMemoryActivity(props.state.query, value))
}

function onLatencyToggle(bucket: SessionLatencyBucket): void {
  emitQuery(toggleLatencyBucket(props.state.query, bucket))
}

function onGroup(value: string | null): void {
  emitQuery({ ...props.state.query, group: value, view: null })
}

function onSort(value: string): void {
  const [field, direction] = value.startsWith("-") ? [value.slice(1), "desc"] : [value, "asc"]
  if (!(SESSION_SORT_FIELDS as readonly string[]).includes(field!)) return
  emitQuery({ ...props.state.query, sort: { field, direction: direction as "asc" | "desc" }, view: null })
}

function sortValue(): string {
  const sort = props.state.query.sort
  if (!sort) return "-last_activity"
  return `${sort.direction === "desc" ? "-" : ""}${sort.field}`
}

function onPreset(value: string): void {
  if (value === "") {
    emitQuery({ ...props.state.query, range: { preset: null, from: null, to: null }, view: null })
    return
  }
  if (value === "custom") return
  const preset = value as SessionRangePreset
  const window = presetWindow(latestActivity.value, preset)
  emitQuery({
    ...props.state.query,
    range: { preset, from: window?.from ?? null, to: window?.to ?? null },
    view: null,
  })
}

function onBrush(window: { from: string; to: string }): void {
  emitQuery({ ...props.state.query, range: { preset: "custom", from: window.from, to: window.to }, view: null })
}

function toUtcInput(value: string): string {
  const time = Date.parse(value)
  return Number.isFinite(time) ? new Date(time).toISOString().slice(0, 16) : ""
}

function onRangeInput(key: "from" | "to", value: string): void {
  const iso = value === "" ? null : `${value.length === 16 ? `${value}:00` : value}.000Z`
  emitQuery(
    {
      ...props.state.query,
      range: {
        preset: "custom",
        from: key === "from" ? iso : props.state.query.range.from,
        to: key === "to" ? iso : props.state.query.range.to,
      },
      view: null,
    },
    true,
  )
}

function onClear(): void {
  emit("update", {
    live: { ...props.state.live, status: null, agentId: null, cursor: null },
    query: { clauses: [], range: { preset: null, from: null, to: null }, sort: null, group: null, view: "all" },
  })
}

function onClearStatus(): void {
  emitLive({ status: null })
}

function onAgent(value: string | null): void {
  if (value !== props.state.live.agentId) emitLive({ agentId: value })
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

const searchBar = ref<InstanceType<typeof SessionFilterBar> | null>(null)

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
  previewOpen.value = true
}

function openSelected(): void {
  const row = selectedRow.value
  if (!row || !import.meta.client) return
  const active = document.activeElement
  if (active instanceof HTMLElement && active.closest("a, button, input, select, textarea")) return
  void navigateTo(`/sessions/${encodeURIComponent(row.id)}?return=${encodeURIComponent(props.returnTo)}`)
}

function onTableSelect(id: string): void {
  selectedId.value = id
  previewOpen.value = true
}

function refresh(): void {
  void Promise.all([sessions.refresh(), agentsState.refresh()]).catch(() => undefined)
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
      title="Sessions"
      state="live"
      :verdict="verdict"
      contract="operator.sessions.read.v1"
      scope="Organization"
      :range="range"
      :coverage="coverage"
      :request="failure?.requestId ?? null"
      :notes="HEADER_NOTES"
    >
      <div class="text-sm text-fg-3">Find a conversation by what was said, who said it, or what happened in it.</div>
      <template #actions>
        <IxChip mono :title="`Capture policy: ${contentChip}`">{{ contentChip }}</IxChip>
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
      resource="sessions"
      contract="operator.sessions.read.v1"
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
      <SessionFilterBar
        ref="searchBar"
        :state="state.query"
        :filters-open="filtersOpen && !unavailable"
        :panel-id="FILTER_PANEL_IDS.sessions"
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
        title="Could not read sessions"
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

      <IxPanel v-if="!unavailable" title="Sessions over time" sub="drag to set the time range" flush>
        <template #actions>
          <IxChip mono dashed>Proposed contract</IxChip>
          <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
            <span class="sr-only">Time range</span>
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
        </template>

        <div class="flex flex-col gap-3 px-4 py-3">
          <SessionOverTimeChart
            :series="series"
            :from="state.query.range.from"
            :to="state.query.range.to"
            :overlaps-loaded="chartOverlapsRows"
            @brush="onBrush"
          />
          <div class="flex flex-wrap items-end gap-3">
            <label class="flex flex-col gap-1">
              <span class="ix-label">From (UTC)</span>
              <input
                type="datetime-local"
                class="ix-input h-8 text-xs"
                :value="state.query.range.from ? toUtcInput(state.query.range.from) : ''"
                @change="onRangeInput('from', ($event.target as HTMLInputElement).value)"
              >
            </label>
            <label class="flex flex-col gap-1">
              <span class="ix-label">To (UTC)</span>
              <input
                type="datetime-local"
                class="ix-input h-8 text-xs"
                :value="state.query.range.to ? toUtcInput(state.query.range.to) : ''"
                @change="onRangeInput('to', ($event.target as HTMLInputElement).value)"
              >
            </label>
            <button
              v-if="state.query.range.from || state.query.range.to || state.query.range.preset"
              type="button"
              class="ix-button-secondary h-8 px-2.5 text-xs"
              @click="onPreset('')"
            >
              Clear range
            </button>
            <p class="ml-auto max-w-[46ch] text-[0.6875rem] leading-4 text-fg-3">
              The read takes no time window, so this range filters the page that was loaded. A preset ends at the newest
              loaded row.
            </p>
          </div>
        </div>
      </IxPanel>

      <div
        v-if="!unavailable"
        class="grid min-w-0 gap-4"
        :class="
          filtersOpen
            ? 'grid-cols-[minmax(0,1fr)] wide:grid-cols-[270px_minmax(0,1fr)_470px]'
            : 'grid-cols-[minmax(0,1fr)] wide:grid-cols-[minmax(0,1fr)_470px]'
        "
      >
        <div v-if="filtersOpen" class="min-w-0">
          <SessionFilterPanel
            :scope="{ status: state.live.status, agentId: state.live.agentId }"
            :options="{ agents: agentFilterOptions(agents, state.live.agentId) }"
            :facets="facets"
            :latency="latency"
            :loaded="allRows.length"
            :view-note="viewNote"
            :facet-selection-count="state.query.clauses.length"
            @toggle="onFacetToggle"
            @toggle-memory="onMemoryToggle"
            @toggle-latency="onLatencyToggle"
            @clear="onClear"
            @agent="onAgent"
            @clear-status="onClearStatus"
          />
        </div>

        <IxPanel title="Sessions" :sub="resultText" flush class="min-w-0">
          <template #actions>
            <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
              <span class="sr-only">Sort</span>
              <span aria-hidden="true">Sort:</span>
              <select
                class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
                aria-label="Sort"
                :value="sortValue()"
                @change="onSort(($event.target as HTMLSelectElement).value)"
              >
                <option v-for="field in SESSION_SORT_FIELDS" :key="field" :value="`-${field}`">
                  {{ SESSION_SORT_LABELS[field] }}
                </option>
              </select>
            </label>
            <SessionColumnsMenu v-model="columns" />
            <button
              type="button"
              class="ix-button-secondary inline-flex h-7 items-center gap-1.5 px-2 text-xs 2xl:hidden"
              aria-haspopup="dialog"
              @click="previewOpen = true"
            >
              <Eye :size="13" :stroke-width="2" aria-hidden="true" />
              Preview
            </button>
          </template>

          <div class="flex flex-col">
            <GovernTabBar
              :tabs="segmentTabs"
              :model-value="activeSegment"
              :badges="segmentBadges"
              aria-label="Session status segments"
              panel-id="session-results"
              @update:model-value="segment = $event as SessionSegment['id']"
            />

            <div id="session-results" role="tabpanel" :aria-labelledby="`govern-tab-${activeSegment}`" class="min-w-0">
              <SessionTable
                v-if="loading || shownRows.length > 0"
                :groups="groups"
                :loading="loading"
                :columns="columns"
                :return-to="returnTo"
                :selected-id="selectedRowId"
                @select="onTableSelect"
              />
              <div v-else class="p-4">
                <SessionEmptyState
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
              aria-label="Session pages"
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
                :disabled="!sessions.data?.pagination.has_more || !sessions.data?.pagination.next_cursor || refreshing"
                @click="emitLive({ cursor: sessions.data?.pagination.next_cursor ?? null })"
              >
                Next page
              </button>
            </nav>
          </div>
        </IxPanel>

        <PreviewDock v-model:open="previewOpen" title="Preview" sub="j / k to move · Enter to open">
          <SessionPreviewPanel :row="selectedRow" :return-to="returnTo" />
        </PreviewDock>
      </div>

      <p class="sr-only" aria-live="polite">
        {{ selectedRow ? `Previewing ${selectedRow.shortId}` : "No session selected" }}
      </p>
    </template>
  </div>
</template>
