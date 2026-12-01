<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxHisto from "@/components/ix/IxHisto.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AgentBarList from "./AgentBarList.vue"
import AgentMemoryFilters from "./AgentMemoryFilters.vue"
import MemoryEmptyState from "@/components/console/memory/list/MemoryEmptyState.vue"
import MemoryFilterBar from "@/components/console/memory/list/MemoryFilterBar.vue"
import MemoryTable from "@/components/console/memory/live/MemoryTable.vue"
import { useOperatorMemories } from "@/composables/useOperatorData"
import { useProposedAgentActivity, proposedAgentMismatch } from "@/lib/agent-content"
import { useAgentDetail } from "@/lib/agent-detail"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import { memoryContentByMemory, useProposedMemoryIndex } from "@/lib/memory-content"
import {
  MEMORY_CATEGORY_LABELS,
  MEMORY_CATEGORY_ORDER,
  type MemoryColumnId,
  type MemoryConfidenceBucket,
  type MemoryFlag,
} from "@/lib/memory-list"
import {
  activeSavedView,
  buildMemoryFacets,
  buildMemoryRows,
  confidenceFacet,
  countWithoutClause,
  filterMemoryRowsByQuery,
  groupMemoryRows,
  memoryFlagsFacet,
  MEMORY_SAVED_VIEWS,
  savedViewById,
  searchTextOf,
  setSearchText,
  sortMemoryRows,
  toggleConfidenceBucket,
  toggleFacetValue,
  toggleFlag,
} from "@/lib/memory-view"
import { parseQuery, type QueryClause, type QueryState } from "@/lib/query"
import { operatorAuthStatus } from "@/lib/operator-error"
import { serializeLiveMemoryQuery, type LiveMemoryQuery } from "~~/shared/operator/memory-query"
import type { AgentTabState } from "@/lib/agent-view"
import { AGENT_EMPTY_SCOPE } from "@/lib/agent-view"

/**
 * `/agents/:id/memories` — the Memories tab (board 28).
 *
 * The Memories index **scoped to one agent**: the same table, query bar, saved
 * views, flags, confidence buckets and empty states are reused, with `agent_id`
 * fixed by the route.
 *
 * The remembered text is the proposed memory contract, marked in every cell that
 * shows it; the category counts and the Needs review figures are the live rows on
 * this page. "Memory written over time" has no served series, so it is the
 * proposed activity contract and says so.
 */
const props = defineProps<{ state: AgentTabState; returnTo: string }>()
const emit = defineEmits<{ update: [state: AgentTabState] }>()

const read = useAgentDetail()
const agent = computed(() => read.agent)
const proposed = useProposedMemoryIndex()
const activity = useProposedAgentActivity()

const memoryQuery = computed<LiveMemoryQuery>(() => ({
  agentId: agent.value?.id ?? AGENT_EMPTY_SCOPE,
  sessionId: null,
  status: null,
  category: null,
  cursor: props.state.live.cursor,
  limit: props.state.live.limit,
}))
const memories = useOperatorMemories(() => serializeLiveMemoryQuery(memoryQuery.value))

const contentByMemoryId = computed(() => memoryContentByMemory(proposed))
const built = computed(() => {
  if (!agent.value) return { rows: [], predicates: new Map() }
  return buildMemoryRows(memories.data.value?.data ?? [], [agent.value], contentByMemoryId.value, false)
})
const allRows = computed(() => built.value.rows)
const predicates = computed(() => built.value.predicates)
const filtered = computed(() => filterMemoryRowsByQuery(allRows.value, predicates.value, props.state.query))
const sorted = computed(() => sortMemoryRows(filtered.value, props.state.query.sort))
const groups = computed(() => groupMemoryRows(sorted.value, props.state.query.group))
const shown = computed(() => groups.value.flatMap((group) => group.rows))

const facets = computed(() => buildMemoryFacets(allRows.value, predicates.value, props.state.query))
const flags = computed(() => memoryFlagsFacet(allRows.value, predicates.value, props.state.query))
const confidence = computed(() => confidenceFacet(allRows.value, predicates.value, props.state.query))

const loading = computed(
  () => memories.status.value === "pending" && !memories.data.value && !memories.error.value,
)
const refreshing = computed(() => memories.status.value === "pending" && memories.data.value !== null)
const failure = computed(() => memories.error.value)
const authStatus = computed<401 | 403 | null>(() => operatorAuthStatus(failure.value))

const filtersOpen = ref(false)
onMounted(() => {
  if (import.meta.client && window.innerWidth >= 1024) filtersOpen.value = true
})
const columns = ref<MemoryColumnId[]>([])

const activeView = computed(() => {
  const declared = activeSavedView(props.state.query)
  if (declared) return declared
  return props.state.query.clauses.length === 0 ? "all" : null
})
const views = computed(() =>
  MEMORY_SAVED_VIEWS.map((view) => ({ id: view.id, label: view.label, active: view.id === activeView.value })),
)

const resultText = computed(() =>
  loading.value ? "Reading the page…" : `${shown.value.length} of ${allRows.value.length} match`,
)

/**
 * The table's links return to the organization index narrowed to this agent.
 * The memory detail sanitises its return target to `/memories…`, so handing it the
 * agent tab URL would silently drop the scope; this shape survives and keeps the
 * reader inside the agent's memories.
 */
const scopedReturn = computed(() =>
  agent.value ? `/memories?agent_id=${encodeURIComponent(agent.value.id)}` : "/memories",
)

const categoryItems = computed(() => {
  const counts = new Map<string, number>()
  for (const row of filtered.value) counts.set(row.category, (counts.get(row.category) ?? 0) + 1)
  return MEMORY_CATEGORY_ORDER.filter((category) => (counts.get(category) ?? 0) > 0).map((category) => ({
    label: MEMORY_CATEGORY_LABELS[category],
    value: counts.get(category) ?? 0,
    tone: `var(--ix-cat-${category})`,
  }))
})

/** 96 fifteen-minute buckets folded to 24 hourly bars; the sum, not an average. */
const writes = computed(() => {
  const values = activity.data.memory_writes
  const bars: number[] = []
  for (let index = 0; index < values.length; index += 4) {
    bars.push(values.slice(index, index + 4).reduce((sum, value) => sum + value, 0))
  }
  return bars
})

const mismatch = computed(() => (agent.value ? proposedAgentMismatch(activity.data, agent.value.slug) : null))

const review = computed(() => {
  const rows = filtered.value
  return [
    { label: "Quarantined", value: rows.filter((row) => row.status === "quarantined").length },
    { label: "Never retrieved", value: rows.filter((row) => row.neverRetrieved).length },
    { label: "Merged here", value: rows.filter((row) => row.status === "merged_into").length },
  ]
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
  emitQuery(toggleFacetValue(props.state.query, field, value, selected))
}

function onFlagToggle(flag: MemoryFlag): void {
  emitQuery(toggleFlag(props.state.query, flag))
}

function onConfidenceToggle(bucket: MemoryConfidenceBucket): void {
  emitQuery(toggleConfidenceBucket(props.state.query, bucket))
}

function onGroup(value: string | null): void {
  emitQuery({ ...props.state.query, group: value ?? "none", view: null })
}

function onClear(): void {
  emit("update", {
    live: { ...props.state.live, cursor: null },
    query: { clauses: [], range: { preset: null, from: null, to: null }, sort: null, group: "none", view: "all" },
  })
}

function onEmptyAction(kind: "clear" | "widen" | "first-page" | "remove-last"): void {
  if (kind === "first-page") {
    emit("update", { live: { ...props.state.live, cursor: null }, query: props.state.query })
    return
  }
  if (kind === "widen") {
    onClear()
    return
  }
  if (kind === "remove-last") {
    onRemoveToken(props.state.query.clauses.length - 1)
    return
  }
  onClear()
}

function refresh(): void {
  void memories.refresh()
}

function onFirstPage(): void {
  emit("update", { live: { ...props.state.live, cursor: null }, query: props.state.query })
}

function onNextPage(): void {
  emit("update", {
    live: { ...props.state.live, cursor: memories.data.value?.pagination.next_cursor ?? null },
    query: props.state.query,
  })
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <MemoryFilterBar
      :state="state.query"
      :filters-open="filtersOpen"
      :panel-id="FILTER_PANEL_IDS.agentMemories"
      :search-text="searchTextOf(state.query)"
      placeholder="Search memories of this agent…"
      :group-options="[
        { value: 'category', label: 'category' },
        { value: 'status', label: 'status' },
        { value: 'source', label: 'source' },
      ]"
      @search="onSearch"
      @submit="onSubmit"
      @remove="onRemoveToken"
      @toggle-filters="filtersOpen = !filtersOpen"
      @group="onGroup"
    />

    <div class="flex flex-wrap items-center gap-2">
      <IxChip mono>agent {{ agent?.slug ?? read.shortId }}</IxChip>
      <IxChip mono>all time</IxChip>
      <span class="text-[0.6875rem] leading-4 text-fg-3">The agent is fixed by the route; every other control filters this page.</span>
    </div>

    <IxSavedViews :views="views" @select="onSavedView" />

    <IxVerdict
      v-if="authStatus === 401"
      tone="unavailable"
      eyebrow="Live operator read"
      title="An operator session is required to read this agent's memories"
      body="Sign in with a session that can read this organization. No fixture rows are substituted."
      sign-in
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <IxVerdict
      v-else-if="authStatus === 403"
      tone="unavailable"
      eyebrow="Live operator read"
      title="This session cannot read the memory index"
      body="The signed-in session lacks the operator.memories.read.v1 grant. Signing in again does not grant it; an owner has to change the role."
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <IxVerdict
      v-else-if="failure"
      tone="unavailable"
      eyebrow="Live operator read"
      title="Memory read unavailable"
      body="The operator API did not return this agent's memories. Showing nothing rather than old data. Your filters are kept."
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <div
      v-else
      class="grid min-w-0 items-start gap-4"
      :class="
        filtersOpen
          ? 'lg:grid-cols-[270px_minmax(0,1fr)] 2xl:grid-cols-[270px_minmax(0,1fr)_320px]'
          : '2xl:grid-cols-[minmax(0,1fr)_320px]'
      "
    >
      <div v-if="filtersOpen" class="min-w-0">
        <AgentMemoryFilters
          :facets="facets"
          :flags="flags"
          :confidence="confidence"
          :loaded="allRows.length"
          @toggle="onFacetToggle"
          @toggle-flag="onFlagToggle"
          @toggle-confidence="onConfidenceToggle"
          @clear="onClear"
        />
      </div>

      <IxPanel title="Memories of this agent" :sub="resultText" flush class="min-w-0">
        <div class="flex flex-col">
          <MemoryTable
            v-if="loading || shown.length > 0"
            :groups="groups"
            :loading="loading"
            :columns="columns"
            :return-to="scopedReturn"
            :selected-id="null"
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

          <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
            <IxSourceLabel source="operator.memories.read.v1 · agent_id fixed by the route · text proposed" />
            <nav v-if="shown.length > 0 || state.live.cursor" class="flex items-center gap-2" aria-label="Memory pages">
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
                :disabled="!memories.data.value?.pagination.has_more || refreshing"
                @click="onNextPage"
              >
                Next page
              </button>
            </nav>
          </div>
        </div>
      </IxPanel>

      <div class="flex min-w-0 flex-col gap-4">
        <IxPanel title="By category" :sub="`${shown.length} on this page`">
          <AgentBarList :items="categoryItems" label="Memories by category" empty-label="No memories match this view" />
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="operator.memories.read.v1 · this page" />
          </p>
        </IxPanel>

        <IxPanel title="Memory written over time" sub="per hour">
          <div class="mb-2 flex flex-wrap items-center gap-2">
            <IxProposedChip subject="write series" />
          </div>
          <IxHisto :bars="writes" label="Memory writes over the proposed 24-hour window" tone="memory" :height="52" />
          <p v-if="mismatch" class="mt-2 rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3" role="note">
            {{ mismatch }}
          </p>
          <p class="mt-2 border-t border-line-subtle pt-2">
            <IxSourceLabel source="proposed agent.activity.v1" />
          </p>
        </IxPanel>

        <IxPanel title="Needs review" sub="this page">
          <dl class="flex flex-col">
            <div v-for="item in review" :key="item.label" class="flex h-8 items-center justify-between gap-3 border-b border-line-subtle last:border-b-0">
              <dt class="text-[0.84375rem] text-fg-3">{{ item.label }}</dt>
              <dd class="font-mono text-xs tabular-nums text-fg-1">{{ item.value }}</dd>
            </div>
          </dl>
          <p class="mt-2 text-[0.625rem] leading-4 text-fg-3">
            Counts cover the rows loaded on this page. A "written this week" count needs a served window and is not claimed.
          </p>
        </IxPanel>
      </div>
    </div>
  </div>
</template>
