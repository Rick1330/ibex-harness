<script setup lang="ts">
import { computed } from "vue"
import { ArrowLeft, Copy } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxKpi from "@/components/ix/IxKpi.vue"
import IxKpiRow from "@/components/ix/IxKpiRow.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import GovernShortcutsDialog from "@/components/console/govern/primitives/GovernShortcutsDialog.vue"
import ExploreRunRawPanel from "@/components/console/explore/run/ExploreRunRawPanel.vue"
import RunEvidencePanel from "@/components/console/explore/run/RunEvidencePanel.vue"
import RunRecallPanel from "@/components/console/explore/run/RunRecallPanel.vue"
import RunRelatedPanel from "@/components/console/explore/run/RunRelatedPanel.vue"
import RunWaterfallPanel from "@/components/console/explore/run/RunWaterfallPanel.vue"
import { useConsoleDemo } from "@/composables/useConsoleDemo"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { demoTraceDetail } from "@/lib/console-demo"
import { safeExploreReturn } from "@/lib/return-to"
import { formatGovernStampMillis } from "@/lib/govern-format"
import { operatorFailureDetail } from "@/lib/operator-error"
import {
  COMPLETENESS_LABELS,
  EXPLORE_RUN_NOTES,
  EXPLORE_TRACE_DETAIL_CONTRACT,
  PUBLICATION_LABELS,
  TRACE_STATUS_LABELS,
  runKpis,
  type RunKpi,
} from "@/lib/explore-view"

/**
 * Run detail (board 13).
 *
 * One live read: `operator.trace-detail.v1`. Every figure, span, candidate and
 * section state on the page comes from that payload. The sections it names as
 * unavailable are the contract's own statement, and they render as "not exposed"
 * with the contract path rather than being filled from a proposed shape.
 *
 * The tabs inside "Evidence by section" are the panel's own sections — the page
 * itself has no tab bar, because the design puts the record on one screen.
 */
const route = useRoute()
const runId = computed(() => String(route.params.runId ?? ""))
const returnTo = computed(() => safeExploreReturn(route.query.return))

// Keyed on the id alone: a new run must re-read rather than re-label the previous payload.
definePageMeta({ key: (pageRoute) => String(pageRoute.params.runId ?? "") })

const detailState = useTraceDetail(runId.value)
const demo = useConsoleDemo()
const demoDetail = computed(() => (demo.value ? demoTraceDetail(runId.value) : null))
const demoActive = computed(() => demo.value && !detailState.data.value && Boolean(demoDetail.value))
const detail = computed(() => detailState.data.value ?? (demoActive.value ? demoDetail.value : null))

const errorStatus = computed(() => {
  const status = (detailState.error.value as { statusCode?: number } | null)?.statusCode
  return status ?? null
})
const authIssue = computed(() => !demoActive.value && (errorStatus.value === 401 || errorStatus.value === 403))
const notFound = computed(() => errorStatus.value === 404)
const reading = computed(() => detail.value === null && !detailState.error.value)
const failed = computed(() => !demoActive.value && Boolean(detailState.error.value))

const kpis = computed(() => (detail.value ? runKpis(detail.value) : []))

/** The board's small delta line under each run figure, where the payload carries one. */
function kpiDelta(kpi: RunKpi): string | undefined {
  if (kpi.id === "duration") return kpi.value === "Not recorded" ? undefined : detail.value?.error_code ?? undefined
  if (kpi.id === "recalled") return kpi.detail.split(" · ")[0]
  if (kpi.id === "tools") return kpi.detail
  if (kpi.id === "evidence") return kpi.detail
  return undefined
}

const headerState = computed<"live" | "partial" | "illustrative">(() =>
  demoActive.value ? "illustrative" : detail.value ? "live" : "partial",
)

const verdict = computed(() => {
  if (authIssue.value) {
    return {
      tone: "unavailable" as const,
      title: "Operator session required",
      body: "Run evidence is read with your session. No preview record is substituted for a refused read.",
      signIn: true,
    }
  }
  if (failed.value) {
    return {
      tone: "unavailable" as const,
      title: "Run evidence unavailable",
      body: `${notFound.value ? "The run is not in this organization, so it is reported the same way another tenant's run would be." : operatorFailureDetail(detailState.error.value)} Nothing here is reconstructed from the list row that linked to it.`,
      signIn: false,
    }
  }
  return null
})

const eyebrowState = computed(() => {
  const value = detail.value
  if (!value) return null
  return {
    status: TRACE_STATUS_LABELS[value.status],
    completeness: COMPLETENESS_LABELS[value.evidence.completeness],
    publication: PUBLICATION_LABELS[value.evidence.publication_state],
    missing: value.unavailable_sections.length,
  }
})

function copyLink(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(`${window.location.origin}${route.fullPath}`)
}

function copyRunId(): void {
  if (!import.meta.client) return
  void navigator.clipboard.writeText(runId.value)
}

function backToList(): void {
  void navigateTo(returnTo.value)
}

const { helpOpen } = useGovernShortcuts({
  keys: { y: copyLink },
})

const shortcutGroups = [
  {
    title: "This page",
    rows: [
      { keys: "y", label: "Copy a link to this run" },
      { keys: "g x", label: "Go to Explore" },
      { keys: "?", label: "Show this sheet" },
    ],
  },
]

useHead(() => ({
  title: `${detail.value?.run_id ?? runId.value} · Run detail · IBEX Console`,
}))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      :title="`Run ${runId}`"
      :state="headerState"
      :observed="detail?.evidence.observed_at ?? null"
      :scope="demoActive ? `ibex-demo · illustrative run ${runId}` : `Current organization · run ${runId}`"
      :contract="EXPLORE_TRACE_DETAIL_CONTRACT"
      :verdict="
        demoActive
          ? 'Illustrative development data: this run detail is a recorded fixture and makes no production claim.'
          : detail
            ? 'This is the validated detail payload for one run, read with your operator session. Sections the contract did not supply are named as unrecorded rather than filled in.'
            : 'The detail read did not resolve. Nothing here is reconstructed from the list row that linked to it.'
      "
      :range="detail ? `evidence observed ${formatGovernStampMillis(detail.evidence.observed_at)}` : 'run identifier supplied by the caller'"
      :notes="EXPLORE_RUN_NOTES"
    >
      <template #back>
        <NuxtLink
          :to="returnTo"
          class="inline-flex items-center gap-1 text-xs text-fg-3 transition-colors hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          <ArrowLeft :size="12" :stroke-width="1.9" aria-hidden="true" />
          Explore
        </NuxtLink>
      </template>

      <template #eyebrow>
        <div class="mt-1 flex flex-wrap items-center gap-2">
          <button type="button" class="ix-button-secondary inline-flex h-6 items-center gap-1 px-1.5 text-[0.6875rem]" @click="copyRunId">
            <Copy :size="11" :stroke-width="1.9" aria-hidden="true" />
            Copy id
          </button>
        </div>
      </template>

      <template #actions>
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" @click="copyLink">
          <Copy :size="13" :stroke-width="1.9" aria-hidden="true" />
          Copy link
        </button>
      </template>

      <div v-if="detail && eyebrowState" class="flex flex-wrap items-center gap-1.5">
        <IxBadge :tone="detail.status === 'error' ? 'crit' : 'ok'">{{ eyebrowState.status }}</IxBadge>
        <IxBadge :tone="detail.evidence.completeness === 'complete' ? 'ok' : 'warn'">{{ eyebrowState.completeness }}</IxBadge>
        <IxBadge :tone="detail.evidence.publication_state === 'published' ? 'neutral' : 'warn'">{{ eyebrowState.publication }}</IxBadge>
        <IxChip as="span" mono :title="detail.trace_id">trace {{ detail.trace_id }}</IxChip>
        <IxChip v-if="detail.session_id" as="span" mono :title="detail.session_id">session {{ detail.session_id.slice(0, 8) }}</IxChip>
        <IxChip v-if="detail.agent_id" as="span" mono :title="detail.agent_id">agent {{ detail.agent_id.slice(0, 8) }}</IxChip>
        <IxChip v-if="detail.directive?.content_hash" as="span" mono :title="detail.directive.content_hash">
          directive {{ detail.directive.content_hash.slice(0, 8) }}
        </IxChip>
        <IxChip as="span" dashed mono title="The model name is not part of operator.trace-detail.v1">model not exposed</IxChip>
      </div>
    </ConsolePageHeader>

    <IxVerdict
      v-if="verdict"
      :tone="verdict.tone"
      :title="verdict.title"
      :body="verdict.body"
      :sign-in="verdict.signIn"
    >
      <template v-if="detailState.error.value && !authIssue" #actions>
        <button type="button" class="ix-button-secondary" @click="detailState.refresh()">Retry</button>
        <button type="button" class="ix-button-secondary" @click="backToList">Back to Explore</button>
      </template>
    </IxVerdict>

    <template v-if="detail">
      <div class="run-kpis">
        <IxKpiRow>
          <IxKpi
            v-for="kpi in kpis"
            :key="kpi.id"
            :label="kpi.label"
            :value="kpi.value"
            :delta="kpiDelta(kpi)"
          />
        </IxKpiRow>
      </div>

      <RunWaterfallPanel :detail="detail" />

      <div class="grid min-w-0 gap-4 xl:grid-cols-[1.7fr_1fr]">
        <RunRecallPanel :detail="detail" />
        <RunEvidencePanel :detail="detail" />
      </div>

      <div class="grid min-w-0 gap-4 xl:grid-cols-[1.7fr_1fr]">
        <IxPanel title="Raw" sub="metadata only · payloads not exposed" flush>
          <div class="px-4 py-3">
            <ExploreRunRawPanel :detail="detail" />
          </div>
        </IxPanel>
        <RunRelatedPanel :detail="detail" />
      </div>
    </template>

    <div v-else-if="reading" class="flex flex-col gap-2 rounded-lg border border-line-subtle bg-surface px-4 py-10 text-center">
      <p class="text-sm font-medium text-fg-1">Reading run evidence</p>
      <p class="mx-auto max-w-[60ch] text-xs leading-5 text-fg-3">
        The layout is held while the tenant-scoped detail resolves. Nothing is drawn from the list row that linked here.
      </p>
    </div>

    <GovernEmptyState
      v-else-if="!authIssue"
      :title="`No run record for ${runId.length > 20 ? `${runId.slice(0, 20)}…` : runId}`"
      reason="The identifier resolved to nothing inside your organization. Run evidence is never reconstructed from an identifier, and another organization's run is reported the same way."
      next-step="Check the run id against the query that produced it, or open the trace to see the runs that do exist."
      action-label="Back to Explore"
      @action="backToList"
    />

    <GovernShortcutsDialog v-model:open="helpOpen" :groups="shortcutGroups" />
  </div>
</template>

<style scoped>
/* Board 94: at 390 six figures do not fit on one line; two per row stays readable. */
@media (max-width: 767px) {
  .run-kpis :deep(.ix-kpi) {
    flex: 1 1 42%;
    border-right: 0;
    border-bottom: 1px solid var(--ix-line-subtle);
  }

  .run-kpis :deep(.ix-kpi:nth-child(odd)) {
    border-right: 1px solid var(--ix-line-subtle);
  }

  .run-kpis :deep(.ix-kpi:nth-last-child(-n + 2)) {
    border-bottom: 0;
  }

  .run-kpis :deep(.ix-kpi-value) {
    font-size: 1.25rem;
    white-space: nowrap;
  }

  .run-kpis :deep(.ix-kpi-value-row) {
    flex-wrap: wrap;
  }

  .run-kpis :deep(.ix-kpi-meta) {
    align-items: flex-start;
  }
}
</style>
