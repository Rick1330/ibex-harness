<script setup lang="ts">
import { computed } from "vue"
import { ArrowLeft, Ban } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import {
  EVIDENCE_DELETIONS_CONTRACT,
  describeEvidenceReadFailure,
  evidenceAuthStatus,
  evidenceFailureMeta,
  operatorRequestId,
} from "@/lib/evidence-read"
import {
  erasureDetailFor,
  useProposedErasureDetails,
  PROPOSED_ERASURE_DETAIL_CONTRACT,
} from "@/lib/evidence-content"
import {
  ERASURE_STATUS_LABELS,
  ERASURE_STATUS_TONE,
  findErasureJob,
  receiptRows,
  receiptScopeRows,
  receiptVerdict,
} from "@/lib/evidence-erasure"
import type { OperatorEvidenceDeletions } from "~~/shared/operator/contracts"

/**
 * The erasure receipt (board 36).
 *
 * Board 36 draws three panels: the steps (one row per store, plus the request and
 * the seal), what was affected, and what an operator can do. The per-store rows
 * are served by `operator.evidence.deletions.v1`; the scope counts are a labelled
 * proposed contract, so the panel carries the chip and the values are never
 * inferred. The console cannot re-run an erasure, and the board says so.
 */
const props = defineProps<{
  receiptId: string
  deletions: OperatorEvidenceDeletions | null
  error: unknown
  pending: boolean
}>()

const emit = defineEmits<{ refresh: [] }>()

const proposed = useProposedErasureDetails()
const detail = computed(() => erasureDetailFor(proposed.data, props.receiptId))

const loading = computed(() => props.pending && props.deletions === null && !props.error)
const failure = computed(() => (props.error ? describeEvidenceReadFailure(props.error) : null))
const authStatus = computed(() => evidenceAuthStatus(failure.value))
const unavailable = computed(() => failure.value !== null && authStatus.value === null)
const job = computed(() => findErasureJob(props.deletions, props.receiptId))

const verdict = computed(() =>
  receiptVerdict({
    job: job.value,
    jobId: props.receiptId,
    loading: loading.value,
    authIssue: authStatus.value !== null,
    failed: unavailable.value,
    deletionsRead: props.deletions !== null,
  }),
)
const verdictTone = computed(() =>
  verdict.value.tone === "healthy" ? "healthy" : verdict.value.tone === "attention" ? "attention" : "unknown",
)

const shortId = computed(() => (props.receiptId.length > 12 ? `${props.receiptId.slice(0, 8)}…` : props.receiptId))
const statusLabel = computed(() => (job.value ? ERASURE_STATUS_LABELS[job.value.status] : null))
const statusTone = computed(() => (job.value ? ERASURE_STATUS_TONE[job.value.status] : "neutral"))

const steps = computed(() => receiptRows({ job: job.value, detail: detail.value, jobId: props.receiptId }))
const scope = computed(() => receiptScopeRows(detail.value))

const requestMeta = computed(() => evidenceFailureMeta(failure.value, EVIDENCE_DELETIONS_CONTRACT))
const requestId = computed(() => operatorRequestId(props.error))

function copyRequestId(): void {
  const id = requestId.value
  if (!id || !import.meta.client) return
  void navigator.clipboard?.writeText(id)
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      :title="`Erasure receipt ${shortId}`"
      state="live"
      :verdict="`${verdict.title} ${verdict.body}`"
      :contract="EVIDENCE_DELETIONS_CONTRACT"
      scope="organization · tenant-scoped read"
      range="last 30 days"
      :observed="deletions?.observed_at ?? null"
      :request="failure?.requestId ?? null"
    >
      <template #back>
        <NuxtLink
          to="/evidence"
          class="inline-flex items-center gap-1 text-xs text-fg-3 transition-colors hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          <ArrowLeft :size="12" :stroke-width="1.9" aria-hidden="true" />
          Back to Evidence
        </NuxtLink>
      </template>
      <div class="mt-1 flex flex-wrap items-center gap-2 text-xs text-fg-3">
        <IxBadge v-if="statusLabel" :tone="statusTone === 'ok' ? 'ok' : statusTone === 'crit' ? 'crit' : 'warn'">
          {{ statusLabel }}
        </IxBadge>
        <IxChip v-if="detail" mono>subject {{ detail.subject }}</IxChip>
        <span v-if="job" class="font-mono">requested {{ formatGovernStamp(job.created_at) }}</span>
      </div>
    </ConsolePageHeader>

    <IxVerdict
      :tone="verdictTone"
      eyebrow="Receipt"
      :title="verdict.title"
      :body="verdict.body"
      :meta="requestMeta"
      :sign-in="authStatus === 401"
    >
      <template #actions>
        <button v-if="unavailable || authStatus === 401" type="button" class="ix-button-secondary" @click="emit('refresh')">
          Retry
        </button>
      </template>
    </IxVerdict>

    <template v-if="!unavailable && authStatus === null && job">
      <div class="grid min-w-0 gap-4 xl:grid-cols-[1.3fr_1fr]">
        <IxPanel title="Erasure steps" sub="one row per store">
          <EvidenceSkeleton v-if="loading" :rows="5" label="Erasure steps" />
          <ol v-else class="flex flex-col">
            <li
              v-for="step in steps"
              :key="step.id"
              class="flex flex-wrap items-center gap-3 border-t border-line-subtle py-3 first:border-t-0 first:pt-0"
            >
              <IxDot :tone="step.tone === 'neutral' ? 'neutral' : step.tone" />
              <b class="w-[15rem] shrink-0 text-sm font-medium text-fg-1">{{ step.label }}</b>
              <span class="min-w-0 flex-1 text-xs leading-5 text-fg-2">{{ step.detail }}</span>
              <span class="whitespace-nowrap font-mono text-xs text-fg-3">
                {{ step.at ? formatGovernStamp(step.at) : "no timestamp recorded" }}
              </span>
            </li>
          </ol>
        </IxPanel>

        <div class="flex min-w-0 flex-col gap-4">
          <IxPanel title="What was affected">
            <template v-if="detail" #actions>
              <IxProposedChip :subject="PROPOSED_ERASURE_DETAIL_CONTRACT" />
            </template>
            <IxKv
              v-if="detail"
              :items="scope.map((row) => ({ label: row.label, value: row.value ?? 'not recorded', mono: Boolean(row.value) }))"
              label="What was affected"
            />
            <div v-else class="flex flex-col gap-2">
              <IxNotExposed
                v-for="row in scope"
                :key="row.label"
                :label="row.label"
                reason="not exposed"
                :source="row.contract"
              />
            </div>
          </IxPanel>

          <IxPanel title="What an operator can do">
            <div class="flex items-start gap-2.5 text-xs leading-5 text-fg-2">
              <Ban :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 text-fg-3" aria-hidden="true" />
              <span>
                This surface has no write contract. Re-run the erasure from the control plane, then re-read this receipt. The receipt
                seals once every store reports deleted.
              </span>
            </div>
          </IxPanel>
        </div>
      </div>
    </template>

    <IxVerdict
      v-else-if="unavailable"
      tone="unavailable"
      eyebrow="Live operator read"
      title="Deletion record unavailable"
      :body="failure?.detail ?? 'The upstream read failed. No receipt is reconstructed.'"
      :meta="requestMeta"
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="emit('refresh')">Retry</button>
        <button v-if="requestId" type="button" class="ix-button-secondary" @click="copyRequestId">Copy request id</button>
      </template>
    </IxVerdict>
  </div>
</template>
