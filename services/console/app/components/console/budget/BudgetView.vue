<script setup lang="ts">
import { computed } from "vue"
import { Filter, X } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import BudgetBurnPanel from "./BudgetBurnPanel.vue"
import BudgetReservationsPanel from "./BudgetReservationsPanel.vue"
import { budgetWindowData, useBudgetSurface, BUDGET_RESERVATIONS_CONTRACT } from "@/lib/budget-content"
import { budgetTotals, filterBudgetRows } from "@/lib/budget-detail"
import { BUDGET_WINDOW_LABELS, BUDGET_WINDOWS, type BudgetWindow } from "@/lib/budget-preview"
import type { BudgetListState } from "@/lib/govern-query"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The Budgets page (board 43).
 *
 * Three reads, one seam:
 * - the fixture through `useBudgetSurface`, because the surface is a design-only
 *   preview and the registry says so. `readLive` throws rather than returning a
 *   fixture, so promoting this surface later cannot silently keep the fixture;
 * - the window choice from `BudgetListState.window`, which is the existing URL
 *   contract; the period chip in the query bar is a readout of that value;
 * - the design-state override from `?state=`, which lets the page render the
 *   skeleton, empty, failed, refused and unavailable states the design specifies.
 *
 * The scope and enforcement filters the older URL carries are not rendered: this
 * fixture has one scope kind (agent) and no enforcement column, and a filter that
 * cannot change the rows would be a control that lies.
 */
const props = defineProps<{ state: BudgetListState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: BudgetListState] }>()

const surfaceData = useBudgetSurface()

const windowData = computed(() =>
  surfaceData.data ? budgetWindowData(surfaceData.data, props.state.window) : null,
)
const totals = computed(() => (windowData.value ? budgetTotals(windowData.value.agents) : null))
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

/**
 * The period control names the window it selects. The v2 query bar renders only
 * removable filter tokens, so the window is a labelled select beside it rather
 * than a chip a reader could remove without changing anything.
 */
const windowOptions = computed(() =>
  BUDGET_WINDOWS.map((value) => ({
    value,
    label: surfaceData.data ? budgetWindowData(surfaceData.data, value).label : BUDGET_WINDOW_LABELS[value],
  })),
)

const notes = [
  {
    lead: "Nothing here is served.",
    body: `operator.budgets.reservations.v1 is the intended contract. No operator route serves it, so every amount, percentage and series on this page is a labelled fixture.`,
  },
  {
    lead: "How a percentage is derived.",
    body: "Used is (committed + held) ÷ limit. Held money has not settled, so it is not spend until the hold commits or releases. The committed and limit amounts are printed in the same cell so the share can be checked.",
  },
  {
    lead: "No certified accounting watermark.",
    body: "These figures are not joined to a certified accounting record. A budget view cannot certify cost, billing, or a refund.",
  },
  {
    lead: "What the older URL still carries.",
    body: "The scope and enforcement filters remain valid query parameters, but this fixture is agent-scoped and carries no enforcement column, so neither control is rendered: a filter that cannot narrow the rows would be a control that lies.",
  },
]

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

</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Budgets"
      state="illustrative"
      :verdict="
        totals
          ? `Preview renders ${totals.agents} agent reservations for ${windowData?.label}. The reservations contract is not served, so no figure on this page is cost and no enforcement is claimed.`
          : 'Preview renders agent reservations. The reservations contract is not served, so no figure on this page is cost.'
      "
      :contract="`${BUDGET_RESERVATIONS_CONTRACT} · design only`"
      scope="5 agent scopes · one billing window"
      :range="`${windowData?.label ?? 'No window'} · 24 h burn series`"
      :observed="surfaceData.data?.observedAt"
      coverage="0% live · illustrative only"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">Which reservations are close to their limit?</div>
    </ConsolePageHeader>

    <IxQueryBar
      :tokens="[]"
      :text="state.q"
      label="Filter budget reservations"
      placeholder="Filter by agent…"
      @submit="onQuerySubmit"
    >
      <template #actions>
        <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="text-fg-3">Period</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Budget window"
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
              class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              title="Build a filter (F)"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>

        <button
          v-if="state.q"
          type="button"
          class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          @click="update({ q: '' })"
        >
          <X :size="12" :stroke-width="2" aria-hidden="true" />
          Clear
        </button>
      </template>
    </IxQueryBar>

    <PreviewStatePanel
      :state="effectiveState"
      surface="Budgets"
      :contract="BUDGET_RESERVATIONS_CONTRACT"
      empty-title="No reservation matches this view"
      empty-body="Clear or change the agent filter to widen the search. The fixture holds five agent scopes for this window."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading budget reservations</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 6" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <div v-if="windowData && surfaceData.data" class="flex min-w-0 flex-col gap-4">
        <BudgetReservationsPanel :rows="filtered" />
        <BudgetBurnPanel :burn="surfaceData.data.burn" />
        <div class="flex flex-wrap items-center justify-between gap-2">
          <IxNotExposed
            label="Illustrative fixtures"
            reason="no operator route is served for this surface yet"
            source="design only"
          />
          <IxChip mono dashed>observed {{ surfaceData.data.observedAt }}</IxChip>
        </div>
      </div>
    </PreviewStatePanel>
  </div>
</template>
