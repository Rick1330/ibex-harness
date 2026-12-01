<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AuthVerdict from "@/components/console/auth/AuthVerdict.vue"
import AgentActivityChart from "./AgentActivityChart.vue"
import AgentSessionFilters from "./AgentSessionFilters.vue"
import SessionEmptyState from "@/components/console/session/list/SessionEmptyState.vue"
import SessionFilterBar from "@/components/console/session/list/SessionFilterBar.vue"
import SessionTable from "@/components/console/session/live/SessionTable.vue"
import { useCapturePolicy } from "@/composables/useCapturePolicy"
import { useOperatorSessions } from "@/composables/useOperatorData"
import { proposedAgentMismatch, useProposedAgentActivity } from "@/lib/agent-content"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import { useAgentDetail } from "@/lib/agent-detail"
import { contentBySession, presetWindow, rangeLabel, useProposedConversation } from "@/lib/session-content"
import { parseQuery, type QueryClause, type QueryState } from "@/lib/query"
import type { SessionColumnId } from "@/lib/session-list"
import { operatorAuthStatus } from "@/lib/operator-error"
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
  setSearchText,
  sortSessionRows,
  toggleFacetValue,
  toggleLatencyBucket,
  toggleMemoryActivity,
  type SessionLatencyBucket,
  type SessionMemoryActivity,
  type SessionRangePreset,
} from "@/lib/session-view"
import { serializeLiveSessionQuery, type LiveSessionQuery } from "~~/shared/operator/session-query"
import type { OperatorAgent, SessionStatus } from "~~/shared/operator/contracts"
import { AGENT_EMPTY_SCOPE, type AgentTabState } from "@/lib/agent-view"

/**
 * `/agents/:id/sessions` — the Sessions tab (board 27).
 *
 * This is the Sessions index **narrowed to one agent**: the same table, query bar,
 * saved views, facets and empty states are reused, and `agent_id` is fixed by the
 * route rather than by a control. Only `cursor`, `limit` and the query language
 * travel in the address bar.
 *
 * The chart is the proposed activity series: `operator.sessions.read.v1` returns
 * no bucketed history, so a live-derived chart could only describe the page that
 * was loaded while claiming to describe seven days.
 */
const props = defineProps<{ state: AgentTabState; returnTo: string }>()
const emit = defineEmits<{ update: [state: AgentTabState] }>()

const read = useAgentDetail()
const agent = computed(() => read.agent)
const activity = useProposedAgentActivity()
const mismatch = computed(() => (agent.value ? proposedAgentMismatch(activity.data, agent.value.slug) : null))
const conversation = useProposedConversation()
const capture = useCapturePolicy()

const statusOf = computed<SessionStatus | null>(() => {
  const values = facetSelection(props.state.query, "status")
  if (values.length !== 1) return null
  const value = values[0]
  return value === "active" || value === "completed" || value === "abandoned" || value === "error" ? value : null
})

const liveQuery = computed<LiveSessionQuery>(() => ({
  agentId: agent.value?.id ?? AGENT_EMPTY_SCOPE,
  status: statusOf.value,
  cursor: props.state.live.cursor,
  limit: props.state.live.limit,
}))
const sessions = useOperatorSessions(() => serializeLiveSessionQuery(liveQuery.value))

const orgDefaultMode = computed<"full_content" | "metadata_only">(
  () => capture.state.value?.org_default ?? "metadata_only",
)
const agentOverrides = computed(() => capture.state.value?.agent_overrides ?? {})
const contentBySessionId = computed(() => contentBySession(conversation.data))

const built = computed(() => {
  if (!agent.value) return { rows: [], predicates: new Map() }
  return buildSessionRows(
    sessions.data.value?.data ?? [],
    [agent.value as OperatorAgent],
    contentBySessionId.value,
    orgDefaultMode.value,
    agentOverrides.value,
    false,
  )
})
const allRows = computed(() => built.value.rows)
const predicates = computed(() => built.value.predicates)
const filtered = computed(() => filterSessionRowsByQuery(allRows.value, predicates.value, props.state.query))
const sorted = computed(() => sortSessionRows(filtered.value, props.state.query.sort))
const groups = computed(() => groupSessionRows(sorted.value, props.state.query.group))
const shown = computed(() => groups.value.flatMap((group) => group.rows))

const facets = computed(() => buildSessionFacets(allRows.value, predicates.value, props.state.query))
const latency = computed(() => latencyFacet(allRows.value, predicates.value, props.state.query))

const loading = computed(
  () => sessions.status.value === "pending" && !sessions.data.value && !sessions.error.value,
)
const refreshing = computed(() => sessions.status.value === "pending" && sessions.data.value !== null)
const failure = computed(() => sessions.error.value)
const authStatus = computed<401 | 403 | null>(() => operatorAuthStatus(failure.value))

/**
 * The refusal sentence this tab has always shown. `AuthVerdict` owns the block,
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
        title: "An operator session is required to read this agent's sessions",
        body: "Sign in with a session that can read this organization. No fixture rows are substituted.",
      },
)

const activeView = computed(() => {
  const declared = activeSavedView(props.state.query)
  if (declared) return declared
  return props.state.query.clauses.length === 0 ? "all" : null
})
const views = computed(() =>
  SESSION_SAVED_VIEWS.filter((view) => view.id !== "agent").map((view) => ({
    id: view.id,
    label: view.label,
    active: view.id === activeView.value,
  })),
)
const viewNote = computed(() => savedViewById(activeView.value)?.note ?? null)

const filtersOpen = ref(true)
onMounted(() => {
  if (import.meta.client && window.innerWidth < 1024) filtersOpen.value = false
})
const columns = ref<SessionColumnId[]>(["tokens"])

const latestActivity = computed(() => {
  const times = allRows.value.map((row) => Date.parse(row.activityAt)).filter((value) => Number.isFinite(value))
  return times.length === 0 ? null : new Date(Math.max(...times)).toISOString()
})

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

/* Actions ---------------------------------------------------------------- */

function emitQuery(next: QueryState, resetCursor = false): void {
  emit("update", {
    live: { ...props.state.live, cursor: resetCursor ? null : props.state.live.cursor },
    query: next,
  })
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
    range:
      parsed.state.range.preset || parsed.state.range.from || parsed.state.range.to
        ? parsed.state.range
        : query.range,
    sort: parsed.state.sort ?? query.sort,
    group: parsed.state.group ?? query.group,
    view: null,
  })
}

function onRemoveToken(index: number): void {
  emitQuery({
    ...props.state.query,
    clauses: props.state.query.clauses.filter((_, cursor) => cursor !== index),
    view: null,
  })
}

function onSavedView(id: string): void {
  const view = savedViewById(id)
  if (!view) return
  emitQuery(view.apply(props.state.query), true)
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  emitQuery(toggleFacetValue(props.state.query, field, value, selected), field === "status")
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

function onPreset(value: string): void {
  if (value === "") {
    emitQuery({ ...props.state.query, range: { preset: null, from: null, to: null }, view: null })
    return
  }
  if (value === "custom") return
  const preset = value as SessionRangePreset
  const window = presetWindow(latestActivity.value, preset)
  emitQuery(
    {
      ...props.state.query,
      range: { preset, from: window?.from ?? null, to: window?.to ?? null },
      view: null,
    },
    true,
  )
}

function onClear(): void {
  emit("update", {
    live: { ...props.state.live, cursor: null },
    query: { clauses: [], range: { preset: null, from: null, to: null }, sort: null, group: null, view: "all" },
  })
}

function onClearStatus(): void {
  emitQuery(
    {
      ...props.state.query,
      clauses: props.state.query.clauses.filter((clause) => clause.type === "text" || clause.field !== "status"),
      view: null,
    },
    true,
  )
}

function onEmptyAction(kind: "clear" | "widen" | "first-page" | "remove-last"): void {
  if (kind === "first-page") {
    emit("update", { live: { ...props.state.live, cursor: null }, query: props.state.query })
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

const resultText = computed(() =>
  loading.value ? "Reading the page…" : `${shown.value.length} of ${allRows.value.length} match`,
)

const presetOptions = [
  { value: "15m", label: "Last 15 min" },
  { value: "1h", label: "Last 1 h" },
  { value: "24h", label: "Last 24 h" },
  { value: "7d", label: "Last 7 d" },
  { value: "30d", label: "Last 30 d" },
]

function refresh(): void {
  void sessions.refresh()
}

function onFirstPage(): void {
  emit("update", { live: { ...props.state.live, cursor: null }, query: props.state.query })
}

function onNextPage(): void {
  emit("update", { live: { ...props.state.live, cursor: sessions.data.value?.pagination.next_cursor ?? null }, query: props.state.query })
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <SessionFilterBar
      :state="state.query"
      :filters-open="filtersOpen"
      :panel-id="FILTER_PANEL_IDS.agentSessions"
      :search-text="searchTextOf(state.query)"
      placeholder="Search conversations of this agent…"
      :group-options="[{ value: 'status', label: 'status' }]"
      @search="onSearch"
      @submit="onSubmit"
      @remove="onRemoveToken"
      @toggle-filters="filtersOpen = !filtersOpen"
      @group="onGroup"
    />

    <div class="flex flex-wrap items-center gap-2">
      <IxChip mono>agent {{ agent?.slug ?? read.shortId }}</IxChip>
      <IxChip mono>{{ rangeLabel(state.query.range) }}</IxChip>
      <span class="text-[0.6875rem] leading-4 text-fg-3">The agent is fixed by the route; every other control narrows this page.</span>
    </div>

    <IxSavedViews :views="views" @select="onSavedView" />

    <p v-if="viewNote" class="rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3">
      {{ viewNote }}
    </p>

    <AuthVerdict
      v-if="authStatus"
      :status="authStatus"
      resource="this agent's sessions"
      contract="operator.sessions.read.v1"
      :title="authCopy.title"
      :body="authCopy.body"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </AuthVerdict>

    <IxVerdict
      v-else-if="failure"
      tone="unavailable"
      eyebrow="Live operator read"
      title="Session read unavailable"
      body="The operator API did not return this agent's sessions. Showing nothing rather than old data. Your filters are kept."
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <template v-else>
      <IxPanel title="Sessions of this agent" sub="7 days · proposed series" flush>
        <template #actions>
          <IxProposedChip subject="activity series" />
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
          <AgentActivityChart
            :sessions="activity.data.sessions"
            :errors="activity.data.errors"
            :from="activity.data.from"
            :bucket-minutes="activity.data.bucket_minutes"
            :annotations="[]"
            label="Sessions of this agent"
            :height="120"
          />
          <p class="text-[0.6875rem] leading-4 text-fg-3">
            The chart is the proposed agent activity series, not a bucket aggregate of the rows below.
          </p>
          <p v-if="mismatch" class="rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3" role="note">
            {{ mismatch }}
          </p>
        </div>
      </IxPanel>

      <div
        class="grid min-w-0 gap-4"
        :class="filtersOpen ? 'lg:grid-cols-[270px_minmax(0,1fr)]' : 'lg:grid-cols-[minmax(0,1fr)]'"
      >
        <div v-if="filtersOpen" class="min-w-0">
          <AgentSessionFilters
            :facets="facets"
            :latency="latency"
            :loaded="allRows.length"
            :status="statusOf"
            :facet-selection-count="state.query.clauses.length"
            @toggle="onFacetToggle"
            @toggle-memory="onMemoryToggle"
            @toggle-latency="onLatencyToggle"
            @clear="onClear"
            @clear-status="onClearStatus"
          />
        </div>

        <IxPanel title="Sessions" :sub="resultText" flush class="min-w-0">
          <div class="flex flex-col">
            <SessionTable
              v-if="loading || shown.length > 0"
              :groups="groups"
              :loading="loading"
              :columns="columns"
              :return-to="returnTo"
              :selected-id="null"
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

            <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
              <IxSourceLabel source="operator.sessions.read.v1 · agent_id fixed by the route" />
              <nav v-if="shown.length > 0 || state.live.cursor" class="flex items-center gap-2" aria-label="Session pages">
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!state.live.cursor || refreshing"
                  @click="onFirstPage"
                >
                  First page
                </button>
                <button
                  type="button"
                  class="ix-button-secondary h-7 px-2.5 text-xs"
                  :disabled="!sessions.data.value?.pagination.has_more || refreshing"
                  @click="onNextPage"
                >
                  Next page
                </button>
              </nav>
            </div>
          </div>
        </IxPanel>
      </div>
    </template>
  </div>
</template>
