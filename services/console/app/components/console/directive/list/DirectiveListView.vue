<script setup lang="ts">
import { computed, ref, watch } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AuthVerdict from "@/components/console/auth/AuthVerdict.vue"
import DirectiveColumnsMenu from "./DirectiveColumnsMenu.vue"
import DirectiveEmptyState from "./DirectiveEmptyState.vue"
import DirectiveFilterBar from "./DirectiveFilterBar.vue"
import DirectiveFilterPanel from "./DirectiveFilterPanel.vue"
import DirectiveTable from "./DirectiveTable.vue"
import DirectiveVersionsRail from "./DirectiveVersionsRail.vue"
import { useSurfaceData } from "@/lib/surface-data"
import { createReadFailureRecorder } from "@/lib/read-failure"
import { applyOperatorResponse } from "@/composables/useOperatorData"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { parseQuery, type QueryClause, type QueryState } from "@/lib/query"
import {
  activeSavedView,
  buildDirectiveFacets,
  countWithoutClause,
  DIRECTIVE_LIST_CONTRACT,
  DIRECTIVE_OPTIONAL_COLUMNS,
  DIRECTIVE_RANGE_LABELS,
  DIRECTIVE_SAVED_VIEWS,
  DIRECTIVE_SORT_FIELDS,
  DIRECTIVE_SORT_LABELS,
  directiveAuthStatus,
  directiveFailureMeta,
  directiveHref,
  directiveKpis,
  directiveRangeLabel,
  describeDirectiveReadFailure,
  facetSelection,
  filterDirectiveRows,
  groupDirectiveRows,
  presetWindow,
  savedViewById,
  sortDirectiveRows,
  stateClause,
  stateClauseValue,
  stateFilterValue,
  toDirectiveRows,
  toggleFacetValue,
  type DirectiveColumnId,
  type DirectivePredicateRows,
  type DirectiveRangePreset,
  type DirectiveReadFailure,
  type DirectiveRow,
  type DirectiveStateClauseValue,
  type DirectivesViewState,
} from "@/lib/directive-view"
import { formatGovernNumber } from "@/lib/govern-format"
import { currentListRowId, nextFlatRowId } from "@/lib/ix-table"
import { serializeLiveDirectiveListQuery, type DirectiveStateFilter } from "~~/shared/operator/directive-query"
import type { PublicOperatorDirectivePage } from "~~/shared/operator/public"

/**
 * The Directives index (board 31, with boards 03/04/05 behaviour).
 *
 * Board 31 draws five figures, the query bar, and two columns: the table and the
 * selected directive's release timeline with its metric compare. Nothing else is
 * on the page, so nothing else renders here.
 *
 * Reads: `operator.directives.read.v1` through `useSurfaceData`. A failed read
 * renders the error verdict and **no rows**, so nothing downstream can fall back
 * to a fixture; the two board columns the contract cannot fill are dashed
 * markers, not dashes. The rail reads the detail contract for the selected row.
 *
 * State: the page owns the URL (`pages/directives/index.vue`); this view emits a
 * new `DirectivesViewState` for every edit. Request-scoped fields reset the
 * cursor; page-scoped filters do not, because they do not change what was read.
 */
const props = defineProps<{ state: DirectivesViewState; returnTo: string }>()
const emit = defineEmits<{ update: [state: DirectivesViewState] }>()

/**
 * The header's About disclosure carries the page's one limitation. The frozen
 * browser suite pins its wording; it is a disclosure, not a sentence under the
 * title, so the page itself stays as bare as the board.
 */
const aboutNotes = [
  {
    lead: "Instruction text and diffs are not part of this contract.",
    body: "A live version means the pointer names it, not that its content was read.",
  },
]

const params = computed(() => serializeLiveDirectiveListQuery(props.state.live).toString())
const failure = useState<DirectiveReadFailure | null>("directives-read-failure", () => null)
// Same lifecycle as the Sessions index: the saved failure describes the last
// read, so a read that resolves clears the refusal an earlier one recorded.
const readFailure = createReadFailureRecorder(failure, describeDirectiveReadFailure)
const requestEvent = useRequestEvent()
const requestFetch = useRequestFetch()

async function readDirectives(): Promise<PublicOperatorDirectivePage> {
  const path = `/api/operator/directives?${params.value}`
  try {
    const page = !requestEvent
      ? ((await requestFetch(path)) as PublicOperatorDirectivePage)
      : await applyOperatorResponse<PublicOperatorDirectivePage>(await requestEvent.fetch(path), (cookie) =>
          requestEvent.node.res.appendHeader("set-cookie", cookie),
        )
    readFailure.clear()
    return page
  } catch (error) {
    readFailure.record(error)
    throw error
  }
}

const directives = useSurfaceData<PublicOperatorDirectivePage>({
  surfaceKey: "directives",
  cacheKey: "directives-index",
  readLive: readDirectives,
  // The surface is live: there is no fixture to fall back to, and the seam never
  // asks for one. A throwing factory keeps that claim in the type system.
  fixture: () => {
    throw new Error("The directives surface is live; there is no fixture fallback.")
  },
})

watch(params, () => {
  void directives.refresh()
})

const page = computed(() => directives.data)
const built = computed<{ rows: DirectiveRow[]; predicates: DirectivePredicateRows }>(() =>
  page.value ? toDirectiveRows(page.value) : { rows: [], predicates: new Map() },
)
const allRows = computed(() => built.value.rows)

const loading = computed(() => directives.pending && page.value === null)
const refreshing = computed(() => directives.pending && page.value !== null)
const unavailable = computed(() => directives.status === "unavailable")
const authStatus = computed(() => directiveAuthStatus(failure.value))
const failureDetail = computed(
  () => failure.value?.message ?? "The operator API did not return a verified snapshot.",
)
const meta = computed(() => directiveFailureMeta(failure.value))
const observedAt = computed(() => page.value?.observed_at ?? null)

/**
 * The refusal sentence this page has always shown. `AuthVerdict` owns the block,
 * the tone, the contract line and the 401/403 remedy; only the page's own
 * wording is passed in, so no page re-implements the refusal to keep its copy.
 */
const authCopy = computed(() =>
  authStatus.value === 403
    ? {
        title: "This session cannot read the directive index",
        body: "The signed-in session lacks the operator.directives.read.v1 grant. Signing in again does not grant it; an owner has to change the role.",
      }
    : {
        title: "An operator session is required to read directives",
        body: "Sign in with a session that can read this organization. No fixture rows are substituted.",
      },
)

const filtered = computed(() => filterDirectiveRows(allRows.value, built.value.predicates, props.state.query))
const sorted = computed(() => sortDirectiveRows(filtered.value, props.state.query.sort))
const groups = computed(() => groupDirectiveRows(sorted.value, props.state.query.group))
const shownRows = computed(() => groups.value.flatMap((group) => group.rows))
const facets = computed(() => buildDirectiveFacets(allRows.value, built.value.predicates, props.state.query))
const kpis = computed(() => directiveKpis(allRows.value, observedAt.value))

const activeView = computed(() => {
  const declared = activeSavedView(props.state.query)
  if (declared) return declared
  return props.state.query.clauses.length === 0 ? "all" : null
})
const views = computed(() =>
  DIRECTIVE_SAVED_VIEWS.map((view) => ({ id: view.id, label: view.label, active: view.id === activeView.value })),
)
const viewNote = computed(() => savedViewById(activeView.value)?.note ?? null)

const selectedId = ref<string | null>(null)
const columns = ref<DirectiveColumnId[]>(
  DIRECTIVE_OPTIONAL_COLUMNS.map((column) => column.id),
)
// Derived, not watched: the first visible row is the default selection, so the
// server and the hydrated client render the same rail on the first pass.
const selectedRowId = computed(() => {
  const rows = shownRows.value
  if (rows.length === 0) return null
  return rows.some((row) => row.id === selectedId.value) ? selectedId.value : rows[0]!.id
})
const selectedRow = computed(() => shownRows.value.find((row) => row.id === selectedRowId.value) ?? null)

// Board 94: the facet panel owns its container; `F` opens it. Board 31 draws the
// page without it, so it starts closed and the board's two columns are the default.
const filtersOpen = ref(false)

const resultText = computed(() => {
  if (loading.value) return "Reading the page…"
  const agents = shownRows.value.length
  const versions = shownRows.value.reduce((sum, row) => sum + row.versionCount, 0)
  return `${formatGovernNumber(agents)} agents · ${formatGovernNumber(versions)} versions`
})

const coverage = computed(() => {
  if (loading.value) return "Reading live data"
  if (unavailable.value) return "No data shown"
  return `${allRows.value.length} rows in one cursor page`
})

const verdict = computed(() => {
  if (loading.value) return "Reading the directive index…"
  if (authStatus.value === 401) return "An operator session is required to read directives"
  if (authStatus.value === 403) return "This session cannot read the directive index"
  if (unavailable.value) return "Directive index unavailable"
  return `${shownRows.value.length} of ${allRows.value.length} directives on this page shown`
})

const range = computed(() => directiveRangeLabel(props.state.query.range))
const latestUpdate = computed(() => {
  const times = allRows.value.map((row) => Date.parse(row.updatedAt)).filter((value) => Number.isFinite(value))
  return times.length === 0 ? null : new Date(Math.max(...times)).toISOString()
})

/* Actions ---------------------------------------------------------------- */

/** One request field and one visible clause, kept in step. */
function liveFrom(state: QueryState, cursor: string | null): DirectivesViewState["live"] {
  const states = facetSelection(state, "state").filter(
    (value): value is DirectiveStateClauseValue => value === "live" || value === "off",
  )
  return {
    ...props.state.live,
    state: states.length === 1 ? stateFilterValue(states[0]!) : "all",
    cursor,
  }
}

function emitQuery(next: QueryState, resetCursor = false): void {
  emit("update", {
    live: liveFrom(next, resetCursor ? null : props.state.live.cursor),
    query: next,
  })
}

function emitLive(patch: Partial<DirectivesViewState["live"]>): void {
  emit("update", { live: { ...props.state.live, cursor: null, ...patch }, query: props.state.query })
}

/**
 * The header's `Filter by state` select.
 *
 * It rewrites the same clause the facet panel shows, so the token in the bar and
 * the select can never disagree: the request field, the token and the URL are
 * one value.
 */
function onState(value: string): void {
  const kept = props.state.query.clauses.filter(
    (clause) => (clause.type !== "text" && clause.field !== "state") || clause.negated,
  )
  const clauses: QueryClause[] =
    value === "all" ? kept : [...kept, stateClause(stateClauseValue(value as Exclude<DirectiveStateFilter, "all">))]
  emitQuery({ ...props.state.query, clauses, view: null }, true)
}

function onSubmit(text: string): void {
  const parsed = parseQuery(text)
  const query = props.state.query
  emitQuery(
    {
      clauses: [...query.clauses, ...parsed.state.clauses],
      range:
        parsed.state.range.preset || parsed.state.range.from || parsed.state.range.to
          ? parsed.state.range
          : query.range,
      sort: parsed.state.sort ?? query.sort,
      group: parsed.state.group ?? query.group,
      view: null,
    },
    true,
  )
}

function onRemoveToken(index: number): void {
  emitQuery({ ...props.state.query, clauses: props.state.query.clauses.filter((_, cursor) => cursor !== index), view: null })
}

function onSavedView(id: string): void {
  const view = savedViewById(id)
  if (!view) return
  emitQuery(view.apply(props.state.query), true)
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  emitQuery(toggleFacetValue(props.state.query, field, value, selected), true)
}

function onGroup(value: string | null): void {
  emitQuery({ ...props.state.query, group: value, view: null })
}

function onSort(value: string): void {
  const [field, direction] = value.startsWith("-") ? [value.slice(1), "desc"] : [value, "asc"]
  if (!(DIRECTIVE_SORT_FIELDS as readonly string[]).includes(field!)) return
  emitQuery({ ...props.state.query, sort: { field: field!, direction: direction as "asc" | "desc" }, view: null })
}

function sortValue(): string {
  const sort = props.state.query.sort
  if (!sort) return "-updated"
  return `${sort.direction === "desc" ? "-" : ""}${sort.field}`
}

function onPreset(value: string): void {
  if (value === "") {
    emitQuery({ ...props.state.query, range: { preset: null, from: null, to: null }, view: null })
    return
  }
  if (value === "custom") return
  const preset = value as DirectiveRangePreset
  const window = presetWindow(latestUpdate.value, preset)
  emitQuery({
    ...props.state.query,
    range: { preset, from: window?.from ?? null, to: window?.to ?? null },
    view: null,
  })
}

function onClear(): void {
  emit("update", {
    live: { ...props.state.live, state: "all", agentId: null, cursor: null },
    query: { clauses: [], range: { preset: null, from: null, to: null }, sort: null, group: null, view: "all" },
  })
}

function onEmptyAction(kind: "clear" | "first-page" | "remove-last"): void {
  if (kind === "first-page") {
    emitLive({ cursor: null })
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
    : countWithoutClause(allRows.value, built.value.predicates, props.state.query, props.state.query.clauses.length - 1),
)

/* Keyboard --------------------------------------------------------------- */

const searchBar = ref<InstanceType<typeof DirectiveFilterBar> | null>(null)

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

/** Move DOM focus with the flattened selection when the reader was in the list. */
function focusSelectedRow(id: string): void {
  if (!import.meta.client) return
  const active = document.activeElement
  if (!(active instanceof Element) || active.closest(".ix-list-root") === null) return
  document.querySelector<HTMLElement>(`[data-key="${CSS.escape(id)}"]`)?.focus()
}

/**
 * The per-group grids yield at a group edge without preventing the default, so
 * this runs at the boundary (or from the table scroll stop) and moves over the
 * flattened shown rows, keeping DOM focus on the destination row.
 */
function move(delta: number): void {
  const currentId = currentListRowId(selectedRowId.value)
  const nextId = nextFlatRowId(shownRows.value, currentId, delta)
  if (nextId === null) return
  selectedId.value = nextId
  focusSelectedRow(nextId)
}

function openSelected(): void {
  const row = selectedRow.value
  if (!row || !import.meta.client) return
  const active = document.activeElement
  if (active instanceof HTMLElement && active.closest("a, button, input, select, textarea")) return
  openDirective(row.id)
}

function openDirective(id: string): void {
  if (!import.meta.client) return
  void navigateTo(directiveHref(id, props.returnTo))
}

function refresh(): void {
  void directives.refresh().catch(() => undefined)
}

function copyRequestId(): void {
  const id = failure.value?.requestId
  if (!id || !import.meta.client) return
  void navigator.clipboard?.writeText(id)
}

const stateOptions: { value: DirectiveStateFilter; label: string }[] = [
  { value: "all", label: "All directives" },
  { value: "active", label: "Active only" },
  { value: "inactive", label: "Inactive only" },
]

const presetOptions = (Object.keys(DIRECTIVE_RANGE_LABELS) as DirectiveRangePreset[]).map((value) => ({
  value,
  label: DIRECTIVE_RANGE_LABELS[value],
}))

const sortOptions = DIRECTIVE_SORT_FIELDS.map((field) => ({ value: `-${field}`, label: DIRECTIVE_SORT_LABELS[field] }))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Directives"
      state="live"
      :verdict="verdict"
      :contract="DIRECTIVE_LIST_CONTRACT"
      scope="Organization"
      :range="range"
      :coverage="coverage"
      :observed="observedAt"
      :request="failure?.requestId ?? null"
      :notes="aboutNotes"
    >
      <div class="text-sm text-fg-3">Which instruction version a new session resolves to, and which versions exist?</div>
      <template #actions>
        <label class="inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="sr-only">Filter by state</span>
          <span aria-hidden="true">State:</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Filter by state"
            :value="state.live.state"
            @change="onState(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in stateOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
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

    <AuthVerdict
      v-if="authStatus"
      :status="authStatus"
      resource="directives"
      contract="operator.directives.read.v1"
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
      <DirectiveFilterBar
        ref="searchBar"
        :state="state.query"
        :filters-open="filtersOpen && !unavailable"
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
        title="Directive index unavailable"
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
        <div v-if="loading" class="h-[5.5rem] rounded-[10px] border border-line bg-surface motion-safe:animate-pulse" aria-hidden="true" />

        <IxKpiRow v-else label="Directives" wrap>
          <IxKpi v-for="kpi in kpis" :key="kpi.label" :label="kpi.label" :value="kpi.value" :helper="kpi.helper" />
        </IxKpiRow>

        <div
          class="grid min-w-0 gap-4"
          :class="
            filtersOpen
              ? 'grid-cols-[minmax(0,1fr)] wide:grid-cols-[270px_minmax(0,1.5fr)_minmax(0,1fr)]'
              : 'grid-cols-[minmax(0,1fr)] wide:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]'
          "
        >
          <div v-if="filtersOpen" class="min-w-0">
            <DirectiveFilterPanel
              :facets="facets"
              :agent-id="state.live.agentId"
              :loaded="allRows.length"
              :view-note="viewNote"
              @toggle="onFacetToggle"
              @clear="onClear"
              @clear-agent="emitLive({ agentId: null })"
            />
          </div>

          <IxPanel title="Directives" :sub="resultText" flush class="min-w-0" title-sr-suffix="table">
            <template #actions>
              <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
                <span class="sr-only">Updated range</span>
                <span aria-hidden="true">Range:</span>
                <select
                  class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
                  aria-label="Updated range"
                  :value="state.query.range.preset ?? ''"
                  @change="onPreset(($event.target as HTMLSelectElement).value)"
                >
                  <option value="">All time</option>
                  <option v-for="preset in presetOptions" :key="preset.value" :value="preset.value">
                    {{ preset.label }}
                  </option>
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
                  <option v-for="field in sortOptions" :key="field.value" :value="field.value">
                    {{ field.label }}
                  </option>
                </select>
              </label>
              <DirectiveColumnsMenu v-model="columns" />
            </template>

            <div class="flex flex-col">
              <DirectiveTable
                v-if="loading || shownRows.length > 0"
                :groups="groups"
                :loading="loading"
                :selected-id="selectedRowId"
                :columns="columns"
                @select="(id) => (selectedId = id || null)"
                @open="openDirective($event)"
              />
              <div v-else class="p-4">
                <DirectiveEmptyState
                  :variant="emptyVariant"
                  :state="state.query"
                  :without-last="withoutLast"
                  @action="onEmptyAction"
                />
              </div>

              <nav
                v-if="shownRows.length > 0 || state.live.cursor"
                class="flex items-center justify-between gap-2 border-t border-line-subtle px-3 py-2"
                aria-label="Directive pages"
              >
                <IxSourceLabel :source="`${DIRECTIVE_LIST_CONTRACT} · limit ${state.live.limit}`" />
                <div class="flex items-center gap-2">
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
                    :disabled="!page?.pagination.has_more || !page?.pagination.next_cursor || refreshing"
                    @click="emitLive({ cursor: page?.pagination.next_cursor ?? null })"
                  >
                    Next page
                  </button>
                </div>
              </nav>
            </div>
          </IxPanel>

          <div class="min-w-0">
            <DirectiveVersionsRail v-if="selectedRow" :row="selectedRow" :return-to="returnTo" />
            <IxNotExposed
              label="Directive text and diff"
              reason="version applies and its effect is measured; the text is not served"
              source="operator.directives.content"
              class="mt-4"
            />
          </div>
        </div>

        <p class="sr-only" aria-live="polite">{{ resultText }}</p>
      </template>
    </template>
  </div>
</template>
