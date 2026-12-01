<script setup lang="ts">
import { computed } from "vue"
import { Filter, Flag } from "@lucide/vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import BudgetBurnPanel from "./BudgetBurnPanel.vue"
import BudgetReservationsPanel from "./BudgetReservationsPanel.vue"
import { budgetWindowData, useBudgetSurface, BUDGET_RESERVATIONS_CONTRACT } from "@/lib/budget-content"
import { clearedBudgetQuery, filterBudgetRows } from "@/lib/budget-detail"
import { BUDGET_WINDOW_LABELS, BUDGET_WINDOWS, type BudgetWindow } from "@/lib/budget-preview"
import type { BudgetListState } from "@/lib/govern-query"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The Budgets page (board 43).
 *
 * The board draws one query bar, two panels side by side (Reservations, then the
 * burn-rate line for the scope nearest its limit) and the illustrative-fixtures
 * row. The period is a token in the bar, not a control of its own, so the window
 * selector renders as the board's token shape and the page keeps its URL state.
 */
const props = defineProps<{ state: BudgetListState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: BudgetListState] }>()

const surfaceData = useBudgetSurface()

const windowData = computed(() =>
  surfaceData.data ? budgetWindowData(surfaceData.data, props.state.window) : null,
)
const filtered = computed(() =>
  windowData.value ? filterBudgetRows(windowData.value.agents, props.state.q) : [],
)

const effectiveState = computed<PreviewState>(() =>
  props.previewState === "fixture" && filtered.value.length === 0 ? "empty" : props.previewState,
)

const filterFields = computed(() =>
  (windowData.value?.agents ?? []).map((row) => ({
    group: "Agent",
    field: `agent:${row.agent}`,
    label: row.agent,
  })),
)

const windowOptions = computed(() =>
  BUDGET_WINDOWS.map((value) => ({
    value,
    label: surfaceData.data ? budgetWindowData(surfaceData.data, value).label : BUDGET_WINDOW_LABELS[value],
  })),
)

function update(patch: Partial<BudgetListState>): void {
  emit("update", { ...props.state, ...patch })
}

function onWindow(value: string): void {
  const window = (BUDGET_WINDOWS as readonly string[]).includes(value) ? (value as BudgetWindow) : "current"
  update({ window })
}

function onFilterField(field: string): void {
  const [, value] = field.split(":")
  if (value) update({ q: value })
}

function onQuerySubmit(text: string): void {
  update({ q: text.slice(0, 120) })
}

const unavailable = computed(() => surfaceData.status === "unavailable")
function retry(): void {
  void surfaceData.refresh()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-col gap-1">
      <h1 class="ix-page-title text-fg-1" tabindex="-1" data-page-title>Budgets</h1>
      <p class="text-sm text-fg-3">Which reservations are close to their limit?</p>
    </header>

    <IxQueryBar
      :tokens="[]"
      :text="state.q"
      label="Filter budget reservations"
      placeholder="Filter by agent…"
      @submit="onQuerySubmit"
      @empty="update(clearedBudgetQuery(state))"
    >
      <template #actions>
        <label
          class="inline-flex h-6 items-stretch overflow-hidden rounded-md border border-line bg-raised font-mono text-xs"
        >
          <span class="flex items-center border-r border-line px-1.5 text-fg-3">period</span>
          <select
            class="cursor-pointer bg-transparent pr-1.5 pl-2 text-fg-1 outline-none"
            aria-label="Budget period"
            :value="state.window"
            @change="onWindow(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in windowOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>

        <IxFilterPopover :fields="filterFields" label="Filter by agent" @select="onFilterField">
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
      title="Could not read budgets"
      body="Showing nothing rather than old data. Your filters are kept."
      meta="operator.budgets.reservations.v1"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <PreviewStatePanel
      v-else
      :state="effectiveState"
      surface="Budgets"
      :contract="BUDGET_RESERVATIONS_CONTRACT"
      empty-title="0 reservations match"
      empty-body="Clear the agent filter."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading budget reservations</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 6" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <template v-if="windowData && surfaceData.data">
        <div class="grid min-w-0 items-stretch gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <BudgetReservationsPanel :rows="filtered" />
          <BudgetBurnPanel :burn="surfaceData.data.burn" />
        </div>

        <IxNotExposed
          label="Illustrative fixtures"
          reason="no operator route is served for this surface yet"
          source="design only"
        />
      </template>
    </PreviewStatePanel>
  </div>
</template>
