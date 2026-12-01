<script setup lang="ts">
import { computed, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import IxSavedViews from "@/components/ix/IxSavedViews.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import EvidenceAttentionPanel from "./list/EvidenceAttentionPanel.vue"
import EvidenceCapturePolicyPanel from "./list/EvidenceCapturePolicyPanel.vue"
import EvidenceCompletenessPanel from "./list/EvidenceCompletenessPanel.vue"
import EvidenceDeliveryChainPanel from "./list/EvidenceDeliveryChainPanel.vue"
import EvidenceDeletionsPanel from "./list/EvidenceDeletionsPanel.vue"
import EvidenceReceiptsPanel from "./list/EvidenceReceiptsPanel.vue"
import { useOperatorEvidenceDeletions, useOperatorEvidenceSummary, usePlatformHealth } from "@/composables/useOperatorData"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import {
  EVIDENCE_DELETIONS_CONTRACT,
  EVIDENCE_SUMMARY_CONTRACT,
  describeEvidenceReadFailure,
  evidenceAuthStatus,
  evidenceFailureMeta,
  type EvidenceReadFailure,
} from "@/lib/evidence-read"
import {
  EVIDENCE_SAVED_VIEWS,
  EVIDENCE_SAVED_VIEW_LABELS,
  buildEvidenceActionItems,
  completenessBands,
  evidenceAttentionState,
  evidenceKpis,
  evidenceVerdict,
  filterEvidenceActions,
  rangeLabel,
  type EvidenceActionItem,
  type EvidenceViewState,
} from "@/lib/evidence-view"
import { useProposedCompleteness } from "@/lib/evidence-content"
import { evidenceDeletionsParams, evidenceSummaryParams, EVIDENCE_TABS, EVIDENCE_TAB_LABELS } from "~~/shared/operator/evidence-query"

/**
 * Evidence (board 34).
 *
 * Two live reads and one proposed read:
 *
 * - `operator.evidence.summary.v1` — capture completeness, delivery counts, the
 *   capture policy and the legal hold. Window-scoped: the only field the API
 *   accepts is `range`.
 * - `operator.evidence.deletions.v1` — tombstone events, erasure jobs with their
 *   per-store receipts, and the audit chain's structural continuity.
 * - the completeness-over-time series has no served contract, so it goes through
 *   the seam as a proposed contract and is labelled wherever it renders.
 *
 * The board's per-run table needs a run-level evidence contract that does not
 * exist; this page therefore renders totals and the derived "needs action" rows,
 * and the deliveries route owns the per-delivery list. Nothing on this page is
 * carried over from an earlier visit: a failed read removes the figures it
 * served.
 */
const props = defineProps<{ state: EvidenceViewState }>()
const emit = defineEmits<{ update: [state: EvidenceViewState] }>()

const ABOUT_NOTES = [
  {
    lead: "What complete capture does not claim.",
    body: "Complete capture is a statement about the record. It is not a delivery guarantee, and it is not a population estimate. A sampled or partial window is reported as sampled or partial, never extrapolated.",
  },
  {
    lead: "Delivery is a separate axis.",
    body: "The outbox carries no run reference, so relay health is reported for the organization, not per run. A complete capture that has not reached its sink is shown as exactly that.",
  },
  {
    lead: "Tombstones and redaction need their own read models.",
    body: "The tombstones view reads the deletion contract. Field-level redaction is not part of any contract behind this page, so it renders as an explicit not-exposed row.",
  },
]

const summaryState = useOperatorEvidenceSummary(() => evidenceSummaryParams(props.state.range))
const deletionsState = useOperatorEvidenceDeletions(() => evidenceDeletionsParams(props.state.range))
const healthState = usePlatformHealth()

const summary = computed(() => summaryState.data.value ?? null)
const deletions = computed(() => deletionsState.data.value ?? null)
const health = computed(() => healthState.data.value ?? null)

const summaryLoading = computed(
  () => summaryState.status.value === "pending" && summary.value === null && !summaryState.error.value,
)
const deletionsLoading = computed(
  () => deletionsState.status.value === "pending" && deletions.value === null && !deletionsState.error.value,
)
const refreshing = computed(() => summaryState.status.value === "pending" && summary.value !== null)

const summaryFailure = computed<EvidenceReadFailure | null>(() =>
  summaryState.error.value ? describeEvidenceReadFailure(summaryState.error.value) : null,
)
const deletionsFailure = computed<EvidenceReadFailure | null>(() =>
  deletionsState.error.value ? describeEvidenceReadFailure(deletionsState.error.value) : null,
)
const authStatus = computed(() => evidenceAuthStatus(summaryFailure.value) ?? evidenceAuthStatus(deletionsFailure.value))
const summaryFailed = computed(() => summaryFailure.value !== null && summaryFailure.value.status !== 401 && summaryFailure.value.status !== 403)
const deletionsFailed = computed(
  () => deletionsFailure.value !== null && deletionsFailure.value.status !== 401 && deletionsFailure.value.status !== 403,
)
const loading = computed(() => summaryLoading.value || (deletionsLoading.value && !summary.value))

const verdict = computed(() =>
  evidenceVerdict({
    summary: summary.value,
    deletions: deletions.value,
    loading: loading.value,
    authIssue: authStatus.value !== null,
    failed: summaryFailed.value,
  }),
)
const verdictTone = computed(() => (verdict.value.tone === "healthy" ? "healthy" : verdict.value.tone === "attention" ? "attention" : "unknown"))

const failureDetail = computed(() => summaryFailure.value?.detail ?? null)
const failureMeta = computed(() => evidenceFailureMeta(summaryFailure.value))
const deletionsMeta = computed(() => evidenceFailureMeta(deletionsFailure.value, EVIDENCE_DELETIONS_CONTRACT))

const kpis = computed(() => evidenceKpis({ summary: summary.value, deletions: deletions.value }))
const missingFigures = computed(() =>
  kpis.value.missing
    .map((group) => (group === "summary" ? "the capture and delivery figures" : "the erasure and audit figures"))
    .join(" and "),
)

const actionItems = computed<EvidenceActionItem[]>(() =>
  buildEvidenceActionItems({ summary: summary.value, deletions: deletions.value }),
)
const visibleActions = computed(() => filterEvidenceActions(actionItems.value, props.state))
/**
 * What the attention panel may say when it holds no row. `settled` is not a
 * gate any more: a list with no row means four different things, and only one of
 * them is "nothing happened".
 */
const attentionState = computed(() =>
  evidenceAttentionState({
    total: actionItems.value.length,
    visible: visibleActions.value.length,
    summaryRead: summary.value !== null,
    deletionsRead: deletions.value !== null,
    loading: loading.value,
  }),
)

const series = useProposedCompleteness()
const bands = computed(() => completenessBands(series.data.points))

/* Ageing is measured against the read's own observation time, never the browser clock. */
const observedAt = computed(() => summary.value?.observed_at ?? deletions.value?.observed_at ?? null)
const observedStamp = computed(() => (observedAt.value ? formatGovernStamp(observedAt.value) : null))

const tabs = EVIDENCE_TABS.map((tab) => ({ value: tab, label: EVIDENCE_TAB_LABELS[tab] }))

const tokens = computed(() => {
  const list = [{ field: "range", value: rangeLabel(props.state.range), negated: false, kind: "filter" as const }]
  if (props.state.q) list.push({ field: "", value: props.state.q, negated: false, kind: "filter" as const })
  return list
})

const views = EVIDENCE_SAVED_VIEWS.map((id) => ({
  id,
  label: EVIDENCE_SAVED_VIEW_LABELS[id],
  active: id === props.state.view,
}))

const resultText = computed(() =>
  `${formatGovernNumber(visibleActions.value.length)} of ${formatGovernNumber(actionItems.value.length)} rows · filtered locally`,
)

const coverageText = computed(() =>
  summary.value || deletions.value
    ? "2 live reads · 2 panels on a proposed contract"
    : "live reads · no value carried over from an earlier read",
)

/**
 * What the About disclosure says. It describes the page, not the failed read:
 * the read's own reason belongs in the verdict beside the data it removed, so
 * the sentence appears once and a strict text match cannot find two copies.
 */
const headerVerdict = computed(() => `${verdict.value.title} ${verdict.value.body}`.trim())

const scopeText = computed(() => "organization · tenant-scoped read")

/* Actions ------------------------------------------------------------------ */

function update(patch: Partial<EvidenceViewState>): void {
  emit("update", { ...props.state, ...patch })
}

function onSubmit(text: string): void {
  const next = text.trim()
  if (!next) return
  update({ q: props.state.q ? `${props.state.q} ${next}`.slice(0, 240) : next.slice(0, 240) })
}

function onRemoveToken(index: number): void {
  // The range token is the read's only field; removing it is a no-op rather than
  // a silent widening of the window.
  if (index === 0) return
  update({ q: "" })
}

function onView(id: string): void {
  update({ view: id as EvidenceViewState["view"] })
}

function clearQuery(): void {
  update({ q: "" })
}

const refreshingAll = ref(false)

async function refreshAll(): Promise<void> {
  refreshingAll.value = true
  try {
    await Promise.allSettled([summaryState.refresh(), deletionsState.refresh(), healthState.refresh()])
  } finally {
    refreshingAll.value = false
  }
}

function copyRequestId(): void {
  const id = summaryFailure.value?.requestId
  if (!id || !import.meta.client) return
  void navigator.clipboard?.writeText(id)
}

function copyCurrentLink(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(window.location.href)
}

const { helpOpen } = useGovernShortcuts({ keys: { r: refreshAll, y: copyCurrentLink } })

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "r", label: "Re-read both contracts" },
      { keys: "y", label: "Copy the canonical link to this view" },
      { keys: "g s", label: "Go to sessions" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="Evidence"
      state="live"
      :verdict="headerVerdict"
      :contract="EVIDENCE_SUMMARY_CONTRACT"
      :scope="scopeText"
      :range="rangeLabel(state.range)"
      :coverage="coverageText"
      :observed="observedStamp"
      :request="summaryFailure?.requestId ?? null"
      :notes="ABOUT_NOTES"
    >
      <div class="text-sm text-fg-3">
        Which runs hold a complete capture, which do not, and did the delivery chain settle?
      </div>
      <template #actions>
        <span class="sr-only" aria-live="polite">{{ refreshingAll ? "Re-reading the evidence contracts" : "" }}</span>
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

    <IxTabs
      :tabs="tabs"
      :model-value="state.tab"
      label="Evidence views"
      activation="manual"
      @update:model-value="update({ tab: $event as EvidenceViewState['tab'] })"
    />

    <template v-if="state.tab === 'coverage'">
      <IxVerdict
        :tone="verdictTone"
        eyebrow="Current read"
        :title="verdict.title"
        :body="failureDetail ? `${verdict.body} ${failureDetail}` : verdict.body"
        :meta="failureMeta"
        :sign-in="authStatus === 401"
      >
        <template #actions>
          <button v-if="summaryFailed || authStatus === 401" type="button" class="ix-button-secondary" @click="refreshAll">
            Retry
          </button>
          <button
            v-if="summaryFailure?.requestId"
            type="button"
            class="ix-button-secondary"
            @click="copyRequestId"
          >
            Copy request id
          </button>
        </template>
      </IxVerdict>

      <IxKpiRow v-if="kpis.kpis.length" label="Evidence figures" wrap>
        <IxKpi
          v-for="kpi in kpis.kpis"
          :key="kpi.id"
          :label="kpi.label"
          :value="kpi.value"
          :helper="kpi.helper"
          :delta="kpi.delta"
          :delta-tone="kpi.deltaTone"
        />
      </IxKpiRow>
      <p v-if="kpis.missing.length" class="text-xs leading-5 text-fg-3">
        {{ missingFigures.charAt(0).toUpperCase() + missingFigures.slice(1) }} did not settle on this visit, so those
        figures are not shown. No zero is substituted for a missing read.
      </p>

      <IxQueryBar
        :tokens="tokens"
        :placeholder="'Filter the action rows and the receipt rows…'"
        label="Filter the evidence rows"
        @submit="onSubmit"
        @remove="onRemoveToken"
        @empty="clearQuery"
      />
      <IxSavedViews :views="views" @select="onView" />

      <EvidenceAttentionPanel
        :items="visibleActions"
        :loading="loading"
        :state="attentionState"
        :result-text="resultText"
      />

      <div class="grid min-w-0 gap-4 xl:grid-cols-[1.3fr_1fr]">
        <EvidenceCompletenessPanel :bands="bands" :loading="summaryLoading" />
        <EvidenceDeliveryChainPanel :summary="summary" :health="health" :loading="summaryLoading" />
      </div>

      <IxVerdict
        v-if="deletionsFailed"
        tone="unavailable"
        eyebrow="Live operator read"
        title="Deletion record unavailable"
        :body="`${deletionsFailure?.detail ?? 'The upstream read failed.'} The erasure receipts below are not shown rather than reconstructed.`"
        :meta="deletionsMeta"
      >
        <template #actions>
          <button type="button" class="ix-button-secondary" @click="refreshAll">Retry</button>
        </template>
      </IxVerdict>

      <div v-else class="grid min-w-0 gap-4 xl:grid-cols-3">
        <EvidenceReceiptsPanel :deletions="deletions" :loading="deletionsLoading" @widen="update({ range: '30d' })" />
        <EvidenceDeletionsPanel :deletions="deletions" :loading="deletionsLoading" />
        <EvidenceCapturePolicyPanel :summary="summary" :loading="summaryLoading" />
      </div>
    </template>

    <template v-else-if="state.tab === 'tombstones'">
      <IxVerdict
        v-if="deletionsFailed"
        tone="unavailable"
        eyebrow="Live operator read"
        title="Deletion record unavailable"
        :body="`${deletionsFailure?.detail ?? 'The upstream read failed.'} No value is inferred from another window.`"
        :meta="deletionsMeta"
      >
        <template #actions>
          <button type="button" class="ix-button-secondary" @click="refreshAll">Retry</button>
        </template>
      </IxVerdict>
      <div v-else class="grid min-w-0 gap-4 xl:grid-cols-2">
        <EvidenceReceiptsPanel :deletions="deletions" :loading="deletionsLoading" @widen="update({ range: '30d' })" />
        <EvidenceDeletionsPanel :deletions="deletions" :loading="deletionsLoading" />
      </div>
    </template>

    <IxVerdict
      v-else-if="state.tab === 'redaction'"
      tone="preview"
      eyebrow="Not part of this contract"
      title="Redaction detail is not part of this contract"
      body="The summary reports how many runs are redacted, not which fields were removed from each. Field-level redaction evidence needs its own read model."
      meta="operator.evidence.redaction"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="update({ tab: 'coverage' })">
          Back to coverage
        </button>
      </template>
    </IxVerdict>

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>
