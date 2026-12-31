<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { Eye, Filter, Layers, Plus, RefreshCw, Search } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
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
  type AgentListState,
  type AgentRow,
} from "@/lib/agent-view"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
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
const columnCount = computed(
  () => 7 + [showTokens.value, showDirective.value, showProvider.value, showModel.value].filter(Boolean).length,
)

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

function focusRow(id: string): void {
  // Focusing a row only selects it: opening the PreviewDock drawer on focus
  // would trap Tab users and re-open the drawer when it restores focus on close.
  selectedId.value = id
}

function selectRow(id: string): void {
  selectedId.value = id
  previewOpen.value = true
}

function onRowActivate(id: string, event: MouseEvent): void {
  const target = event.target
  if (target instanceof HTMLElement && target.closest("a, button, input, select, textarea")) return
  selectRow(id)
}

function move(delta: number): void {
  const list = shown.value
  if (list.length === 0) return
  const index = list.findIndex((row) => row.id === selectedRowId.value)
  const next = Math.min(list.length - 1, Math.max(0, (index === -1 ? 0 : index) + delta))
  selectRow(list[next]!.id)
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

            <section class="ix-scroll min-w-0 overflow-x-auto" aria-label="Agent inventory, scrollable">
              <table class="agent-table w-full min-w-[78rem] table-fixed border-separate border-spacing-0">
                <caption class="sr-only">
                  Agent inventory for this organization. Name, status, slug, provider, model and the all-time counters come
                  from operator.agents.read.v1. The 24-hour sparklines and rates are a proposed agent.activity.v1 contract.
                </caption>
                <colgroup>
                  <col class="w-[14px]">
                  <col>
                  <col class="w-[150px]">
                  <col class="w-[150px]">
                  <col class="w-[150px]">
                  <col class="w-[90px]">
                  <col v-if="showTokens" class="w-[100px]">
                  <col v-if="showDirective" class="w-[70px]">
                  <col v-if="showProvider" class="w-[90px]">
                  <col v-if="showModel" class="w-[100px]">
                  <col class="w-[70px]">
                </colgroup>
                <thead>
                  <tr>
                    <th scope="col"><span class="sr-only">Status</span></th>
                    <th scope="col">Agent</th>
                    <th scope="col">Sessions, 24 h</th>
                    <th scope="col">Error rate</th>
                    <th scope="col">Latency p95</th>
                    <th scope="col" data-align="right">Memories</th>
                    <th v-if="showTokens" scope="col" data-align="right">Tokens</th>
                    <th v-if="showDirective" scope="col">Dir.</th>
                    <th v-if="showProvider" scope="col">Provider</th>
                    <th v-if="showModel" scope="col">Model</th>
                    <th scope="col">Last</th>
                  </tr>
                </thead>
                <tbody>
                  <template v-if="loading">
                    <tr v-for="index in 6" :key="`skeleton-${index}`">
                      <td><span class="block size-2 animate-pulse rounded-full bg-raised" /></td>
                      <td>
                        <span class="mb-1 block h-3 w-40 animate-pulse rounded bg-raised" />
                        <span class="block h-2.5 w-24 animate-pulse rounded bg-raised" />
                      </td>
                      <td><span class="block h-3 w-20 animate-pulse rounded bg-raised" /></td>
                      <td><span class="block h-3 w-20 animate-pulse rounded bg-raised" /></td>
                      <td><span class="block h-3 w-20 animate-pulse rounded bg-raised" /></td>
                      <td data-align="right"><span class="ml-auto block h-3 w-10 animate-pulse rounded bg-raised" /></td>
                      <td v-if="showTokens" data-align="right"><span class="ml-auto block h-3 w-12 animate-pulse rounded bg-raised" /></td>
                      <td v-if="showDirective"><span class="block h-3 w-8 animate-pulse rounded bg-raised" /></td>
                      <td v-if="showProvider"><span class="block h-3 w-16 animate-pulse rounded bg-raised" /></td>
                      <td v-if="showModel"><span class="block h-3 w-20 animate-pulse rounded bg-raised" /></td>
                      <td><span class="block h-3 w-10 animate-pulse rounded bg-raised" /></td>
                    </tr>
                  </template>

                  <template v-else>
                    <template v-for="group in groups" :key="group.key">
                      <tr v-if="groups.length > 1" class="agent-group">
                        <th scope="colgroup" :colspan="columnCount">
                          <span class="text-xs font-medium text-fg-1">{{ group.label }}</span>
                          <span class="ml-2 font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
                        </th>
                      </tr>
                      <tr
                        v-for="row in group.rows"
                        :key="row.id"
                        :data-agent-row="row.id"
                        :data-selected="selectedRowId === row.id ? 'true' : undefined"
                        :tabindex="selectedRowId === row.id ? 0 : -1"
                        @click="onRowActivate(row.id, $event)"
                        @focus="focusRow(row.id)"
                        @keydown.space.prevent.stop="selectRow(row.id)"
                      >
                        <td class="!pl-2">
                          <span class="inline-flex items-center justify-center">
                            <span
                              class="block size-[7px] shrink-0 rounded-full"
                              :class="{
                                'bg-ok': row.status === 'active',
                                'bg-warn': row.status === 'paused',
                                'bg-crit': row.status === 'suspended',
                                'bg-fg-off': row.status === 'archived',
                              }"
                              aria-hidden="true"
                            />
                            <span class="sr-only">{{ AGENT_STATUS_LABELS[row.status] }}</span>
                          </span>
                        </td>

                        <td>
                          <span class="flex min-w-0 items-center gap-2">
                            <AgentAvatar :name="row.name" :size="24" />
                            <NuxtLink
                              :to="agentHref(row)"
                              class="block min-w-0 truncate text-sm font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                              :title="row.name"
                              :aria-current="selectedRowId === row.id ? 'true' : undefined"
                            >
                              {{ row.name }}
                            </NuxtLink>
                          </span>
                          <span class="mt-0.5 block truncate pl-8 font-mono text-[0.6875rem] leading-4 text-fg-3">
                            {{ row.slug }}
                          </span>
                        </td>

                        <td>
                          <AgentSparkCell
                            :values="row.activity?.spark.sessions ?? null"
                            :label="`Sessions for ${row.slug} over 24 hours`"
                            :value="formatGovernNumber(row.totalSessions)"
                            tone="accent"
                          />
                        </td>
                        <td>
                          <AgentSparkCell
                            :values="row.activity?.spark.errors ?? null"
                            :label="`Error rate for ${row.slug} over 24 hours`"
                            :value="row.activity ? `${row.activity.error_rate_pct.toFixed(1)}%` : 'Not exposed'"
                            tone="crit"
                          />
                        </td>
                        <td>
                          <AgentSparkCell
                            :values="row.activity?.spark.latency_ms ?? null"
                            :label="`p95 latency for ${row.slug} over 24 hours`"
                            :value="row.activity ? formatSessionLatency(row.activity.p95_ms) : 'Not exposed'"
                            tone="neutral"
                          />
                        </td>

                        <td data-align="right" class="font-mono text-xs tabular-nums">
                          {{ formatGovernNumber(row.totalMemories) }}
                        </td>
                        <td v-if="showTokens" data-align="right" class="font-mono text-xs tabular-nums">
                          <span :title="`${formatGovernNumber(row.totalTokens)} tokens used`">{{ row.tokensLabel }}</span>
                        </td>

                        <td v-if="showDirective">
                          <span v-if="row.directiveVersion !== null" class="font-mono text-xs text-fg-2">v{{ row.directiveVersion }}</span>
                          <span
                            v-else-if="directiveReadFailed"
                            class="font-mono text-[0.6875rem] text-fg-3"
                            aria-label="Directive pointer unavailable"
                          >—</span>
                          <span v-else class="text-xs text-fg-3">none</span>
                        </td>

                        <td v-if="showProvider" class="truncate text-xs text-fg-2" :title="row.providerLabel">{{ row.providerLabel }}</td>
                        <td v-if="showModel" class="truncate font-mono text-[0.6875rem] text-fg-3" :title="row.model">{{ row.model }}</td>
                        <td class="truncate text-xs whitespace-nowrap text-fg-2">
                          <span :title="formatGovernStamp(row.lastActiveAt)">
                            {{ formatLiveRelative(row.lastActiveAt, nowMs) }}
                          </span>
                        </td>
                      </tr>
                    </template>
                  </template>
                </tbody>
              </table>
            </section>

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

<style scoped>
.agent-table {
  font-size: 0.84375rem;
}

.agent-table thead th {
  position: sticky;
  top: 0;
  z-index: 10;
  height: var(--ix-table-header-height, 32px);
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.5rem;
  background: var(--ix-surface);
  color: var(--ix-fg-3);
  font-size: 0.75rem;
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}

.agent-table thead th[data-align="right"],
.agent-table tbody td[data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.agent-table tbody td {
  height: 3.375rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.5rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
}

.agent-table tbody tr:last-child td {
  border-bottom: 0;
}

.agent-table tbody tr[data-agent-row] {
  cursor: default;
  transition: background-color 120ms ease;
}

.agent-table tbody tr[data-agent-row]:hover {
  background: var(--ix-raised);
}

.agent-table tbody tr[data-agent-row]:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.agent-table tbody tr[data-selected="true"] {
  background: color-mix(in srgb, var(--ix-oxide) 7%, var(--ix-surface));
}

.agent-table tbody tr[data-selected="true"]:hover {
  background: color-mix(in srgb, var(--ix-oxide) 10%, var(--ix-surface));
}

.agent-table tbody tr[data-selected="true"] td:first-child {
  box-shadow: inset 2px 0 0 var(--ix-oxide);
}

.agent-table tbody tr.agent-group th {
  height: 2rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0 0.5rem;
  background: var(--ix-raised);
  text-align: left;
}
</style>
