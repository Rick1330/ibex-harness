<script setup lang="ts">
import { computed, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import DeliveryDetailPanel from "./DeliveryDetailPanel.vue"
import DeliveryOutboxPanel from "./DeliveryOutboxPanel.vue"
import { useOperatorEvidenceSummary } from "@/composables/useOperatorData"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { formatGovernNumber } from "@/lib/govern-format"
import { useProposedDeliveries, PROPOSED_DELIVERIES_CONTRACT } from "@/lib/evidence-content"
import {
  DELIVERY_FILTERS,
  DELIVERY_FILTER_LABELS,
  deliveriesKpis,
  deliveriesRangeLabel,
  deliveriesVerdict,
  filterDeliveryRows,
  toDeliveryRows,
  type DeliveriesViewState,
  type DeliveryRow,
} from "@/lib/evidence-deliveries"
import { describeEvidenceReadFailure, evidenceAuthStatus, evidenceFailureMeta } from "@/lib/evidence-read"
import { evidenceSummaryParams } from "~~/shared/operator/evidence-query"

/**
 * Deliveries (board 35).
 *
 * The KPI row and the chain are counts from `operator.evidence.summary.v1`; the
 * per-delivery rows, their attempts and the retry schedule are not served by any
 * contract, so they render the proposed contract with its marker. A failed
 * summary read removes the counts; it does not remove the proposed rows, and the
 * page says which half is missing rather than presenting one as the other.
 */
const props = defineProps<{ state: DeliveriesViewState }>()
const emit = defineEmits<{ update: [state: DeliveriesViewState] }>()

const ABOUT_NOTES = [
  {
    lead: "Counts are the contract; rows are not.",
    body: "The five figures are delivery states from operator.evidence.summary.v1. The table below them is a proposed contract: no route serves one row per outbox event yet, so those rows are labelled fixtures and make no live claim.",
  },
  {
    lead: "A dead-lettered event is not retried forever.",
    body: "The relay retries a failed delivery on a backoff schedule and moves it to the poison state when the attempts are exhausted. A poisoned row needs a person; the console is read-only and offers no requeue.",
  },
  {
    lead: "Retrying is not delivered.",
    body: "A failed attempt is shown as retrying until the sink acknowledges it. The board counts a row in exactly one state, so the five figures never double-count a delivery.",
  },
]

const summaryState = useOperatorEvidenceSummary(() => evidenceSummaryParams(props.state.range))
const summary = computed(() => summaryState.data.value ?? null)
const failure = computed(() =>
  summaryState.error.value ? describeEvidenceReadFailure(summaryState.error.value) : null,
)
const authStatus = computed(() => evidenceAuthStatus(failure.value))
const unavailable = computed(() => failure.value !== null && authStatus.value === null)
const loading = computed(
  () => summaryState.status.value === "pending" && summary.value === null && !summaryState.error.value,
)
const refreshing = computed(() => summaryState.status.value === "pending" && summary.value !== null)

const proposed = useProposedDeliveries()
const allRows = computed(() => toDeliveryRows(proposed.data.rows))
const rows = computed(() => filterDeliveryRows(allRows.value, props.state))
const kpis = computed(() => deliveriesKpis(summary.value))

const verdict = computed(() =>
  deliveriesVerdict({
    summary: summary.value,
    loading: loading.value,
    authIssue: authStatus.value !== null,
    failed: unavailable.value,
  }),
)
const verdictTone = computed(() =>
  verdict.value.tone === "healthy" ? "healthy" : verdict.value.tone === "attention" ? "attention" : "unknown",
)
const meta = computed(() => evidenceFailureMeta(failure.value))

const tokens = computed(() => [
  { field: "range", value: deliveriesRangeLabel(props.state.range), negated: false, kind: "filter" as const },
  { field: "state", value: DELIVERY_FILTER_LABELS[props.state.state], negated: false, kind: "filter" as const },
])

const views = DELIVERY_FILTERS.filter((value) => value !== "all" && value !== "pending" && value !== "in_flight").map(
  (value) => ({ id: value, label: DELIVERY_FILTER_LABELS[value], active: value === props.state.state }),
)

const resultText = computed(
  () => `${formatGovernNumber(rows.value.length)} of ${formatGovernNumber(allRows.value.length)} proposed rows · filtered locally`,
)

const selectedId = ref<string | null>(null)
const selectedRow = computed<DeliveryRow | null>(() => {
  const list = rows.value
  if (list.length === 0) return null
  return list.find((row) => row.id === selectedId.value) ?? list[0] ?? null
})

const coverage = computed(() => (loading.value ? "reading the delivery counts" : "1 live read · 1 panel on a proposed contract"))

function update(patch: Partial<DeliveriesViewState>): void {
  emit("update", { ...props.state, ...patch })
}

const refreshingAll = ref(false)

async function refreshAll(): Promise<void> {
  refreshingAll.value = true
  try {
    await summaryState.refresh()
  } finally {
    refreshingAll.value = false
  }
}

function onView(id: string): void {
  update({ state: id as DeliveriesViewState["state"] })
}

/**
 * Token removal, per token: the range is a no-op (the summary read needs one),
 * the state token falls back to everything, and the free-text token clears.
 */
function onRemoveToken(index: number): void {
  if (index === 1) {
    update({ state: "all" })
    return
  }
  if (index === 2) update({ q: "" })
}

function onSelectRow(row: DeliveryRow): void {
  selectedId.value = row.id
}

function copyRequestId(): void {
  const id = failure.value?.requestId
  if (!id || !import.meta.client) return
  void navigator.clipboard?.writeText(id)
}

const { helpOpen } = useGovernShortcuts({
  keys: {
    r: refreshAll,
    y: () => {
      if (!import.meta.client) return
      void navigator.clipboard.writeText(window.location.href)
    },
  },
})

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "j / k", label: "Move through the rows" },
      { keys: "r", label: "Re-read the delivery counts" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Deliveries"
      state="live"
      :verdict="`${verdict.title} ${verdict.body}`"
      contract="operator.evidence.summary.v1"
      scope="organization · tenant-scoped read"
      :range="deliveriesRangeLabel(state.range)"
      :coverage="coverage"
      :observed="summary?.observed_at ?? null"
      :request="failure?.requestId ?? null"
      :notes="ABOUT_NOTES"
    >
      <div class="text-sm text-fg-3">
        Evidence outbox: every run that must reach the analytics store, and what happened to it.
      </div>
      <template #actions>
        <span class="sr-only" aria-live="polite">{{ refreshingAll ? "Re-reading the delivery counts" : "" }}</span>
        <button
          type="button"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          :disabled="refreshingAll || refreshing"
          @click="refreshAll"
        >
          <RefreshCw :size="13" :stroke-width="2" :class="{ 'animate-spin': refreshingAll || refreshing }" aria-hidden="true" />
          Re-read
        </button>
      </template>
    </ConsolePageHeader>

    <IxVerdict
      :tone="verdictTone"
      eyebrow="Current read"
      :title="verdict.title"
      :body="verdict.body"
      :meta="meta"
      :sign-in="authStatus === 401"
    >
      <template #actions>
        <button v-if="unavailable || authStatus === 401" type="button" class="ix-button-secondary" @click="refreshAll">
          Retry
        </button>
        <button v-if="failure?.requestId" type="button" class="ix-button-secondary" @click="copyRequestId">
          Copy request id
        </button>
      </template>
    </IxVerdict>

    <IxKpiRow v-if="kpis.length" label="Delivery figures" wrap>
      <IxKpi
        v-for="kpi in kpis"
        :key="kpi.id"
        :label="kpi.label"
        :value="kpi.value"
        :helper="kpi.helper"
        :delta-tone="kpi.tone"
      />
    </IxKpiRow>
    <p v-else class="text-xs leading-5 text-fg-3">
      The delivery counts did not settle on this visit, so no figure is shown. No zero is substituted for a missing read.
    </p>

    <IxQueryBar
      :tokens="tokens"
      placeholder="Filter the proposed rows by run id, destination, error…"
      label="Filter the delivery rows"
      @submit="update({ q: state.q ? `${state.q} ${$event}`.slice(0, 240) : $event.slice(0, 240) })"
      @remove="onRemoveToken"
      @empty="update({ q: '' })"
    />
    <IxSavedViews :views="views" @select="onView" />
    <p class="text-[0.6875rem] leading-4 text-fg-3">{{ resultText }}</p>

    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_620px]">
      <IxPanel
        title="Outbox"
        flush
        :sub="`${formatGovernNumber(rows.length)} of ${formatGovernNumber(allRows.length)} proposed rows`"
      >
        <template #actions>
          <IxProposedChip :subject="PROPOSED_DELIVERIES_CONTRACT" />
        </template>
        <DeliveryOutboxPanel
          :rows="rows"
          :loading="proposed.status === 'unavailable'"
          :selected-id="selectedRow?.id ?? null"
          :filter-label="DELIVERY_FILTER_LABELS[state.state]"
          @select="onSelectRow"
          @clear-filters="update({ state: 'all' })"
        />
      </IxPanel>
      <IxPanel title="Delivery">
        <DeliveryDetailPanel :row="selectedRow" />
      </IxPanel>
    </div>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
