<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { Eye, Filter, Layers, Plus, RefreshCw, Search } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxQueryToken from "@/components/ix/IxQueryToken.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxSpark from "@/components/ix/IxSpark.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import PreviewDock from "@/components/console/preview/PreviewDock.vue"
import AgentAvatar from "./AgentAvatar.vue"
import AgentColumnsMenu from "./AgentColumnsMenu.vue"
import AgentPreviewPanel from "./AgentPreviewPanel.vue"
import AgentSparkCell from "./AgentSparkCell.vue"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { useOperatorAgents, useOperatorDirectives, useOperatorOverview } from "@/composables/useOperatorData"
import { useProposedAgentActivity } from "@/lib/agent-content"
import { operatorRequestId } from "@/lib/agent-read"
import {
  activeAgentSavedView,
  agentColumnVisible,
  agentTagOptions,
  AGENT_LIST_GROUP_LABELS,
  AGENT_LIST_GROUPS,
  AGENT_SAVED_VIEWS,
  AGENT_STATUS_LABELS,
  buildAgentListKpis,
  buildAgentRows,
  DEFAULT_AGENT_COLUMNS,
  groupAgentRows,
  type AgentColumnId,
  type AgentGroup,
  type AgentListState,
  type AgentRow,
} from "@/lib/agent-view"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import { currentListRowId, nextFlatRowId } from "@/lib/ix-table"
import { formatLiveRelative } from "@/lib/live-format"
import { operatorAuthStatus, operatorFailureDetail } from "@/lib/operator-error"
import { formatSessionLatency } from "@/lib/session-list"
import { serializeLiveAgentQuery, type LiveAgentStatus } from "~~/shared/operator/agent-query"

/**
 * The Agents index (board 25).
 *
 * Reads:
 * - `operator.agents.read.v1` for the inventory. A failed read renders the error
 *   verdict and **no rows**, so nothing downstream can fall back to a fixture.
 * - `operator.overview.read.v1` for the organization's agent counts, used only
 *   when it resolves; otherwise the page's own counts are shown and labelled.
 * - `operator.directives.read.v1` for the live directive pointer in the `Dir.`
 *   column. A failed directive read leaves the cell marked, never guessed.
 * - the proposed `agent.activity.v1` contract through the seam, marked wherever a
 *   24-hour series or rate is drawn.
 *
 * State: the page owns the URL; this view emits a new `AgentListState` for every
 * edit. The search field writes the request-scoped `search`; the status and tag
 * chips do too. Grouping and saved views are presentation state.
 */
const props = defineProps<{ state: AgentListState; returnTo: string }>()
const emit = defineEmits<{ update: [state: AgentListState] }>()

const DIRECTIVE_PAGE = new URLSearchParams({ limit: "100", state: "all" })
const SPARK_SUB = "sparklines are 24 h · counters in the right columns are all-time totals"
const agentsState = useOperatorAgents(() => serializeLiveAgentQuery(props.state.live))
const overviewState = useOperatorOverview()
const directivesState = useOperatorDirectives(() => DIRECTIVE_PAGE)
const proposed = useProposedAgentActivity()

const agents = computed(() => agentsState.data.value?.data ?? [])
const pagination = computed(() => agentsState.data.value?.pagination ?? null)
const directives = computed(() => directivesState.data.value?.data ?? [])
const directiveReadFailed = computed(() => Boolean(directivesState.error.value))
const overview = computed(() => overviewState.data.value ?? null)

const pending = computed(() => agentsState.status.value === "pending")
const loading = computed(() => pending.value && !agentsState.data.value && !agentsState.error.value)
const refreshing = computed(() => pending.value && agentsState.data.value !== null)
const failure = computed(() => agentsState.error.value)

const rows = computed(() =>
  buildAgentRows(agents.value, directives.value, (slug) => proposed.data.agents[slug] ?? null),
)
const groups = computed(() => groupAgentRows(rows.value, props.state.group))
const shown = computed(() => groups.value.flatMap((group) => group.rows))
const activeCount = computed(() => rows.value.filter((row) => row.status === "active").length)

const columns = ref<AgentColumnId[]>([...DEFAULT_AGENT_COLUMNS])
const showTokens = computed(() => agentColumnVisible(columns.value, "tokens"))
const showDirective = computed(() => agentColumnVisible(columns.value, "directive"))
const showProvider = computed(() => agentColumnVisible(columns.value, "provider"))
const showModel = computed(() => agentColumnVisible(columns.value, "model"))

const baseColumns: IxTableColumn<never>[] = [
  { key: "status", header: "Status", width: "2rem", srOnlyHeader: true },
  { key: "agent", header: "Agent" },
  { key: "sessions", header: "Sessions, 24 h", width: "150px" },
  { key: "errors", header: "Error rate", width: "150px" },
  { key: "latency", header: "Latency p95", width: "150px" },
  {
    key: "memories",
    header: "Memories",
    width: "90px",
    align: "right",
    mono: true,
    value: (row) => formatGovernNumber((row as AgentRow).totalMemories),
  },
]
const tableColumns = computed<IxTableColumn<never>[]>(() => {
  const list = [...baseColumns]
  if (showTokens.value) list.push({ key: "tokens", header: "Tokens", width: "100px", align: "right", mono: true })
  if (showDirective.value) list.push({ key: "directive", header: "Dir.", width: "70px" })
  if (showProvider.value) list.push({ key: "provider", header: "Provider", width: "90px" })
  if (showModel.value) list.push({ key: "model", header: "Model", width: "100px" })
  list.push({ key: "last", header: "Last", width: "8rem" })
  return list
})

const skeletonRows = Array.from({ length: 6 }, (_, index) => ({ id: `skeleton-${index}` }))
const tableGroups = computed<AgentGroup[]>(() =>
  loading.value ? [{ key: "loading", label: "All agents", rows: [] }] : groups.value,
)
function agentRowKey(row: never): string {
  return (row as { id: string }).id
}

function activityErrorLabel(row: AgentRow): string {
  return row.activity ? `${row.activity.error_rate_pct.toFixed(1)}%` : "Not exposed"
}

function activityLatencyLabel(row: AgentRow): string {
  return row.activity ? formatSessionLatency(row.activity.p95_ms) : "Not exposed"
}

const activeView = computed(() => {
  const declared = activeAgentSavedView(props.state)
  if (declared) return declared
  return props.state.live.search === null && props.state.live.status === null && props.state.live.tags.length === 0
    ? "all"
    : null
})
const views = computed(() =>
  AGENT_SAVED_VIEWS.map((view) => ({ id: view.id, label: view.label, active: view.id === activeView.value })),
)

const selectedId = ref<string | null>(null)
// Derived, not watched: the first visible row is the default selection, so the
// server and the hydrated client render the same preview on the first pass.
const selectedRowId = computed(() => {
  const list = shown.value
  if (list.length === 0) return null
  return list.some((row) => row.id === selectedId.value) ? selectedId.value : list[0]!.id
})
const selectedRow = computed(() => shown.value.find((row) => row.id === selectedRowId.value) ?? null)
const previewOpen = ref(false)
const searchInput = ref<HTMLInputElement | null>(null)

const authStatus = computed<401 | 403 | null>(() => operatorAuthStatus(failure.value))
const failureDetail = computed(() =>
  failure.value && !authStatus.value ? operatorFailureDetail(failure.value) : null,
)
const requestId = computed(() => (failure.value ? operatorRequestId(failure.value) : null))

const kpis = computed(() =>
  buildAgentListKpis({
    agents: agents.value,
    overview: overview.value,
    orgSpark: {
      sessionsLabel: formatGovernNumber(proposed.data.org_24h.sessions),
      sessionsDelta: proposed.data.org_24h.sessions_delta,
      tokensLabel: proposed.data.org_24h.tokens_label,
      tokensDelta: proposed.data.org_24h.tokens_delta,
      sessionsSpark: proposed.data.org_24h.sessions_spark,
      tokensSpark: proposed.data.org_24h.tokens_spark,
    },
  }),
)

const hasFilters = computed(() => Boolean(props.state.live.search || props.state.live.status || props.state.live.tags.length))
const emptyBecauseCursor = computed(() => rows.value.length === 0 && Boolean(props.state.live.cursor) && !hasFilters.value)

const verdict = computed(() => {
  if (loading.value) return "Reading the agent inventory…"
  if (authStatus.value === 401) return "An operator session is required to read agents"
  if (authStatus.value === 403) return "This session cannot read the agent inventory"
  if (failure.value) return "Could not read agents"
  if (rows.value.length === 0) {
    if (emptyBecauseCursor.value) return "No agents on this page"
    return hasFilters.value ? "No agents match these filters" : "No agents in this organization yet"
  }
  return `${formatGovernNumber(shown.value.length)} agents on this page · ${formatGovernNumber(activeCount.value)} active`
})

const coverage = computed(() => {
  if (failure.value) return "No data shown"
  if (loading.value) return "Reading live data"
  return `${formatGovernNumber(rows.value.length)} live rows`
})

const notes = [
  {
    lead: "What this contract does not carry.",
    body: "Health, budget, environment, owner, and drift are not part of this contract and are not shown.",
  },
  {
    lead: "Where the 24-hour sparklines come from.",
    body: "Sessions, error rate and latency over 24 hours render a proposed agent.activity.v1 contract. They are marked proposed, and a cell the fixture does not model says so instead of drawing another agent's series.",
  },
  {
    lead: "Counters describe this page.",
    body: "Status and saved-view counts cover the rows loaded on this page. The API returns no organization total, so none is claimed.",
  },
]

const nowMs = ref<number | null>(null)
let clock: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  nowMs.value = Date.now()
  clock = setInterval(() => {
    nowMs.value = Date.now()
  }, 30_000)
})
onBeforeUnmount(() => {
  if (clock) clearInterval(clock)
})

/* Query bar ------------------------------------------------------------- */

const searchDraft = ref(props.state.live.search ?? "")
let searchTimer: ReturnType<typeof setTimeout> | null = null

watch(
  () => props.state.live.search,
  (value) => {
    if ((value ?? "") !== searchDraft.value) searchDraft.value = value ?? ""
  },
)

function emitLive(patch: Partial<AgentListState["live"]>, preserveView = false): void {
  emit("update", {
    ...props.state,
    live: { ...props.state.live, cursor: null, ...patch },
    view: preserveView ? props.state.view : null,
  })
}

function onSavedView(id: string): void {
  const view = AGENT_SAVED_VIEWS.find((entry) => entry.id === id)
  if (!view) return
  emit("update", view.apply(props.state))
}

function onSearchInput(event: Event): void {
  const value = (event.target as HTMLInputElement).value
  searchDraft.value = value
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    const search = value.trim() || null
    if (search !== props.state.live.search) emitLive({ search })
  }, 250)
}

function onFilterField(field: string): void {
  const [name, value] = field.split(":")
  if (name === "status" && value) {
    emitLive({ status: value as LiveAgentStatus })
    return
  }
  if (name === "tag" && value && !props.state.live.tags.includes(value)) {
    emitLive({ tags: [...props.state.live.tags, value] })
  }
}

const filterFields = computed(() => {
  const statuses = (Object.keys(AGENT_STATUS_LABELS) as LiveAgentStatus[]).map((status) => ({
    group: "Status",
    field: `status:${status}`,
    label: AGENT_STATUS_LABELS[status],
  }))
  const tags = agentTagOptions(agents.value).map((tag) => ({
    group: "Tag",
    field: `tag:${tag}`,
    label: tag,
  }))
  return [...statuses, ...tags]
})

function removeStatus(): void {
  emitLive({ status: null })
}

function removeTag(tag: string): void {
  emitLive({ tags: props.state.live.tags.filter((entry) => entry !== tag) })
}

function onGroup(value: string): void {
  const group = (AGENT_LIST_GROUPS as readonly string[]).includes(value) ? (value as AgentListState["group"]) : "provider"
  emit("update", { ...props.state, group, view: null })
}

function onClear(): void {
  searchDraft.value = ""
  emit("update", { live: { ...props.state.live, search: null, status: null, tags: [], cursor: null }, group: props.state.group, view: "all" })
}

function agentHref(row: AgentRow): string {
  return `/agents/${encodeURIComponent(row.id)}?return=${encodeURIComponent(props.returnTo)}`
}

function refresh(): void {
  void Promise.all([agentsState.refresh(), overviewState.refresh(), directivesState.refresh()]).catch(() => undefined)
}

function onFirstPage(): void {
  emitLive({ cursor: null }, true)
}

function onNextPage(): void {
  emitLive({ cursor: pagination.value?.next_cursor ?? null }, true)
}

/* Selection and shortcuts ----------------------------------------------- */

function selectRow(id: string): void {
  selectedId.value = id
  previewOpen.value = true
}

function onSelectedKey(key: string | null): void {
  selectedId.value = key
  if (key !== null) previewOpen.value = true
}

function onOpenAgent(row: unknown): void {
  if (!import.meta.client) return
  void navigateTo(agentHref(row as AgentRow))
}

/** Move DOM focus with the flattened selection when the reader was in the list. */
function focusSelectedRow(id: string): void {
  if (!import.meta.client) return
  const active = document.activeElement
  if (!(active instanceof Element) || active.closest(".ix-list-root") === null) return
  document.querySelector<HTMLElement>(`[data-key="${CSS.escape(id)}"]`)?.focus()
}

/**
 * The grid prevents the default for keys it handles; the global shortcut layer
 * skips prevented events, so this only runs when the grid yielded (a group edge)
 * or focus stayed on the table scroll stop.
 */
function move(delta: number): void {
  const currentId = currentListRowId(selectedRowId.value)
  const nextId = nextFlatRowId(shown.value, currentId, delta)
  if (nextId === null) return
  selectRow(nextId)
  focusSelectedRow(nextId)
}

function openSelected(): void {
  const row = selectedRow.value
  if (!row || !import.meta.client) return
  const active = document.activeElement
  if (active instanceof HTMLElement && active.closest("a, button, input, select, textarea")) return
  void navigateTo(agentHref(row))
}

useGovernShortcuts({
  keys: {
    j: () => move(1),
    k: () => move(-1),
    enter: openSelected,
  },
  onSearch: () => {
    searchInput.value?.focus()
    searchInput.value?.select()
  },
  onEscape: () => {
    selectedId.value = null
  },
})

function onRetry(): void {
  refresh()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Agents"
      state="live"
      :verdict="verdict"
      contract="operator.agents.read.v1"
      scope="Organization"
      range="24 h sparklines · all-time counters"
      :coverage="coverage"
      :request="requestId"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">Which agents write and read memory, and how are they behaving?</div>
      <template #actions>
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

    <IxVerdict
      v-if="authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read agents"
      body="Sign in to read this organization."
      sign-in
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="onRetry">Retry</button>
      </template>
    </IxVerdict>

    <IxVerdict
      v-else-if="authStatus === 403"
      tone="unavailable"
      eyebrow="Live operator read"
      title="This session cannot read the agent inventory"
      body="The session lacks the operator.agents.read.v1 grant."
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="onRetry">Retry</button>
      </template>
    </IxVerdict>

    <template v-else>
      <div class="flex min-w-0 flex-none flex-wrap items-center gap-2 rounded-[10px] border border-line-strong bg-surface py-1.5 pr-2 pl-3 md:flex-nowrap">
        <Search :size="16" :stroke-width="1.75" class="shrink-0 text-fg-3" aria-hidden="true" />

        <ul v-if="state.live.status || state.live.tags.length" class="flex min-w-0 flex-wrap items-center gap-1.5" aria-label="Active filters">
          <li v-if="state.live.status">
            <IxQueryToken field="status" :value="state.live.status" removable @remove="removeStatus" />
          </li>
          <li v-for="tag in state.live.tags" :key="tag">
            <IxQueryToken field="tag" :value="tag" removable @remove="removeTag(tag)" />
          </li>
        </ul>

        <input
          ref="searchInput"
          v-model="searchDraft"
          type="search"
          class="min-h-6 min-w-24 flex-1 border-0 bg-transparent text-[0.84375rem] text-fg-1 outline-none placeholder:text-fg-3"
          aria-label="Search agents"
          placeholder="Search by name or slug, or add a filter"
          autocomplete="off"
          spellcheck="false"
          @input="onSearchInput"
        >

        <div class="flex shrink-0 items-center gap-1.5">
          <IxFilterPopover :fields="filterFields" label="Add filter" @select="onFilterField">
            <template #trigger>
              <button
                type="button"
                class="inline-flex size-7 items-center justify-center rounded border border-line bg-raised text-fg-2 transition-colors hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                aria-label="Add filter"
              >
                <Plus :size="13" :stroke-width="2" aria-hidden="true" />
              </button>
            </template>
          </IxFilterPopover>

          <button
            v-if="hasFilters"
            type="button"
            class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            @click="onClear"
          >
            <Filter :size="12" :stroke-width="2" aria-hidden="true" />
            Clear
          </button>

          <label class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2">
            <Layers :size="12" :stroke-width="2" aria-hidden="true" />
            <span class="sr-only">Group by</span>
            <span aria-hidden="true">Group by:</span>
            <select
              class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
              aria-label="Group by"
              :value="state.group"
              @change="onGroup(($event.target as HTMLSelectElement).value)"
            >
              <option v-for="group in AGENT_LIST_GROUPS" :key="group" :value="group">
                {{ AGENT_LIST_GROUP_LABELS[group] }}
              </option>
            </select>
          </label>
        </div>
      </div>

      <IxSavedViews :views="views" @select="onSavedView" />

      <IxVerdict
        v-if="failure && !authStatus"
        tone="unavailable"
        eyebrow="Live operator read"
        title="Could not read agents"
        :body="`${failureDetail} Showing nothing rather than old data. Your filters are kept.`"
      >
        <template #actions>
          <button type="button" class="ix-button-secondary" @click="onRetry">Retry</button>
        </template>
      </IxVerdict>

      <template v-else>
        <IxKpiRow label="Agent counters">
          <IxKpi
            v-for="kpi in kpis"
            :key="kpi.id"
            :label="kpi.label"
            :value="kpi.value"
            :delta="kpi.delta"
            :delta-tone="kpi.deltaTone"
            :helper="kpi.helper"
          >
            <template v-if="kpi.proposed" #marker>
              <IxProposedChip subject="24 h figures" />
            </template>
            <template v-if="kpi.spark" #spark>
              <IxSpark :values="kpi.spark" :label="kpi.sparkLabel ?? kpi.label" :tone="kpi.id === 'sessions' ? 'accent' : 'neutral'" :width="84" :height="22" />
            </template>
          </IxKpi>
        </IxKpiRow>

        <IxVerdict
          v-if="rows.length === 0 && !loading"
          tone="unknown"
          eyebrow="Live operator read"
          :title="
            emptyBecauseCursor
              ? 'No agents on this page'
              : hasFilters
                ? 'No agents match these filters'
                : 'No agents in this organization yet'
          "
          :body="
            emptyBecauseCursor
              ? 'This cursor page is empty.'
              : hasFilters
                ? 'No agent matches the current filters.'
                : 'No agent is recorded for this organization.'
          "
        >
          <template #actions>
            <button v-if="state.live.cursor" type="button" class="ix-button-secondary" @click="onFirstPage">First page</button>
            <button v-if="hasFilters" type="button" class="ix-button-secondary" @click="onClear">Clear filters</button>
          </template>
        </IxVerdict>

        <div v-else class="grid min-w-0 gap-4 wide:grid-cols-[minmax(0,1fr)_470px]">
          <IxPanel title="Agents" :sub="SPARK_SUB" flush class="min-w-0" title-sr-suffix="table">
            <template #actions>
              <IxProposedChip subject="24 h series" />
              <AgentColumnsMenu v-model="columns" />
              <button
                type="button"
                class="ix-button-secondary inline-flex h-7 items-center gap-1.5 px-2 text-xs wide:hidden"
                aria-haspopup="dialog"
                @click="previewOpen = true"
              >
                <Eye :size="13" :stroke-width="2" aria-hidden="true" />
                Preview
              </button>
            </template>

            <div class="flex min-w-0 flex-col">
              <section
                v-for="group in tableGroups"
                :key="group.key"
                class="min-w-0"
                :aria-label="tableGroups.length > 1 ? `${group.label} agents` : undefined"
              >
                <h3
                  v-if="tableGroups.length > 1"
                  class="flex items-center gap-2 border-b border-line-subtle bg-surface px-4 py-1.5 text-xs font-medium text-fg-1"
                >
                  {{ group.label }}
                  <span class="font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
                </h3>

                <IxDataTable
                  :columns="tableColumns"
                  :rows="loading ? skeletonRows : group.rows"
                  :label="tableGroups.length > 1 ? `Agent inventory grouped by ${group.label}` : 'Agent inventory'"
                  :row-key="agentRowKey"
                  :selectable="!loading"
                  :decorative-rows="loading"
                  :selected-key="selectedRowId"
                  density="tall"
                  title-key="agent"
                  min-width="83rem"
                  yield-at-ends
                  @update:selected-key="onSelectedKey"
                  @open="onOpenAgent"
                >
                  <template #cell-status="{ row }">
                    <span v-if="loading" class="block size-2 animate-pulse rounded-full bg-raised" aria-hidden="true" />
                    <span v-else class="inline-flex items-center justify-center">
                      <span
                        class="block size-[7px] shrink-0 rounded-full"
                        :class="{
                          'bg-ok': (row as AgentRow).status === 'active',
                          'bg-warn': (row as AgentRow).status === 'paused',
                          'bg-crit': (row as AgentRow).status === 'suspended',
                          'bg-fg-off': (row as AgentRow).status === 'archived',
                        }"
                        aria-hidden="true"
                      />
                      <span class="sr-only">{{ AGENT_STATUS_LABELS[(row as AgentRow).status] }}</span>
                    </span>
                  </template>

                  <template #cell-agent="{ row }">
                    <span v-if="loading" class="flex min-w-0 flex-col gap-1">
                      <span class="block h-3 w-40 animate-pulse rounded bg-raised" />
                      <span class="block h-2.5 w-24 animate-pulse rounded bg-raised" />
                    </span>
                    <template v-else>
                      <span class="flex min-w-0 items-center gap-2">
                        <AgentAvatar :name="(row as AgentRow).name" :size="24" />
                        <NuxtLink
                          :to="agentHref(row as AgentRow)"
                          class="block min-w-0 truncate text-sm font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                          :title="(row as AgentRow).name"
                          :aria-current="selectedRowId === (row as AgentRow).id ? 'true' : undefined"
                        >
                          {{ (row as AgentRow).name }}
                        </NuxtLink>
                      </span>
                      <span class="mt-0.5 block truncate pl-8 font-mono text-[0.6875rem] leading-4 text-fg-3">
                        {{ (row as AgentRow).slug }}
                      </span>
                    </template>
                  </template>

                  <template #cell-sessions="{ row }">
                    <span v-if="loading" class="block h-3 w-20 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <AgentSparkCell
                      v-else
                      :values="(row as AgentRow).activity?.spark.sessions ?? null"
                      :label="`Sessions for ${(row as AgentRow).slug} over 24 hours`"
                      :value="formatGovernNumber((row as AgentRow).totalSessions)"
                      tone="accent"
                    />
                  </template>

                  <template #cell-errors="{ row }">
                    <span v-if="loading" class="block h-3 w-20 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <AgentSparkCell
                      v-else
                      :values="(row as AgentRow).activity?.spark.errors ?? null"
                      :label="`Error rate for ${(row as AgentRow).slug} over 24 hours`"
                      :value="activityErrorLabel(row as AgentRow)"
                      tone="crit"
                    />
                  </template>

                  <template #cell-latency="{ row }">
                    <span v-if="loading" class="block h-3 w-20 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <AgentSparkCell
                      v-else
                      :values="(row as AgentRow).activity?.spark.latency_ms ?? null"
                      :label="`p95 latency for ${(row as AgentRow).slug} over 24 hours`"
                      :value="activityLatencyLabel(row as AgentRow)"
                      tone="neutral"
                    />
                  </template>

                  <template #cell-memories="{ row }">
                    <span v-if="loading" class="ml-auto block h-3 w-10 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <template v-else>{{ formatGovernNumber((row as AgentRow).totalMemories) }}</template>
                  </template>

                  <template #cell-tokens="{ row }">
                    <span v-if="loading" class="ml-auto block h-3 w-12 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <span
                      v-else
                      :title="`${formatGovernNumber((row as AgentRow).totalTokens)} tokens used`"
                    >{{ (row as AgentRow).tokensLabel }}</span>
                  </template>

                  <template #cell-directive="{ row }">
                    <span v-if="loading" class="block h-3 w-8 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <template v-else-if="(row as AgentRow).directiveVersion !== null">
                      <span class="font-mono text-xs text-fg-2">v{{ (row as AgentRow).directiveVersion }}</span>
                    </template>
                    <span
                      v-else-if="directiveReadFailed"
                      class="font-mono text-[0.6875rem] text-fg-3"
                      aria-label="Directive pointer unavailable"
                    >—</span>
                    <span v-else class="text-xs text-fg-3">none</span>
                  </template>

                  <template #cell-provider="{ row }">
                    <span v-if="loading" class="block h-3 w-16 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <span
                      v-else
                      class="block truncate text-xs text-fg-2"
                      :title="(row as AgentRow).providerLabel"
                    >{{ (row as AgentRow).providerLabel }}</span>
                  </template>

                  <template #cell-model="{ row }">
                    <span v-if="loading" class="block h-3 w-20 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <span
                      v-else
                      class="block truncate font-mono text-[0.6875rem] text-fg-3"
                      :title="(row as AgentRow).model"
                    >{{ (row as AgentRow).model }}</span>
                  </template>

                  <template #cell-last="{ row }">
                    <span v-if="loading" class="block h-3 w-10 animate-pulse rounded bg-raised" aria-hidden="true" />
                    <span
                      v-else
                      class="block truncate text-xs whitespace-nowrap text-fg-2"
                      :title="formatGovernStamp((row as AgentRow).lastActiveAt)"
                    >
                      {{ formatLiveRelative((row as AgentRow).lastActiveAt, nowMs) }}
                    </span>
                  </template>
                </IxDataTable>
              </section>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
              <IxSourceLabel :source="`operator.agents.read.v1 · directive pointer from operator.directives.read.v1 · 24 h series proposed`" />
              <nav v-if="rows.length > 0 || state.live.cursor" class="flex items-center gap-2" aria-label="Agent pages">
                <button type="button" class="ix-button-secondary h-7 px-2.5 text-xs" :disabled="!state.live.cursor || refreshing" @click="onFirstPage">
                  First page
                </button>
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!pagination?.has_more || !pagination?.next_cursor || refreshing"
                  @click="onNextPage"
                >
                  Next page
                </button>
              </nav>
            </div>
          </IxPanel>

          <PreviewDock v-model:open="previewOpen" title="Preview" sub="j / k to move · Enter to open">
            <AgentPreviewPanel :row="selectedRow" :return-to="returnTo" :directive-read-failed="directiveReadFailed" />
          </PreviewDock>
        </div>

        <p class="sr-only" aria-live="polite">
          {{ loading ? "Reading the agent inventory" : `${shown.length} agents shown${selectedRow ? ` · previewing ${selectedRow.name}` : ""}` }}
        </p>
      </template>
    </template>
  </div>
</template>
