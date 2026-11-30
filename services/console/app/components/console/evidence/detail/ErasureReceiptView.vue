<script setup lang="ts">
import { computed } from "vue"
import { ArrowLeft, Ban, RefreshCw } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import { EVIDENCE_DELETIONS_CONTRACT, describeEvidenceReadFailure, evidenceAuthStatus, evidenceFailureMeta, operatorRequestId } from "@/lib/evidence-read"
import {
  erasureDetailFor,
  useProposedErasureDetails,
  PROPOSED_ERASURE_DETAIL_CONTRACT,
} from "@/lib/evidence-content"
import {
  ERASURE_STATUS_LABELS,
  ERASURE_STATUS_TONE,
  findErasureJob,
  receiptFenceRows,
  receiptNotCovered,
  receiptRows,
  receiptScopeRows,
  receiptVerdict,
  type ReceiptProof,
} from "@/lib/evidence-erasure"
import type { OperatorEvidenceDeletions } from "~~/shared/operator/contracts"

/**
 * The erasure receipt (board 36).
 *
 * This is the one page in the design that is a receipt, so every row states its
 * proof: a live contract field (`contract`), a field a served erasure-detail
 * route would carry (`proposed`, marked), or a field neither serves (`none`,
 * rendered as a dashed not-covered row). The page never shows a count it cannot
 * attribute, and the seal is derived from the per-store receipts, not asserted.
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
const fence = computed(() => receiptFenceRows({ deletions: props.deletions, detail: detail.value }))
const fenceKnown = computed(() => fence.value.filter((row) => row.proof.kind !== "none"))
const fenceMissing = computed(() => fence.value.filter((row) => row.proof.kind === "none"))
const notCovered = computed(() => receiptNotCovered(detail.value))

const aboutNotes = [
  {
    lead: "A receipt is a claim, and each row names its proof.",
    body: "A row proved by a contract shows the contract's name. A row that needs a proposed contract is marked Proposed. A row neither serves is shown as not covered, with the contract it would need — never a plausible value.",
  },
  {
    lead: "The seal is derived from the store receipts.",
    body: "The receipt seals only when every deployed store reported the subject absent. A failed store keeps it open; the console cannot retry it, and says so rather than offering a control.",
  },
  {
    lead: "The window is the contract's, not the browser's.",
    body: "The deletion contract returns the latest 20 erasure jobs in a window of up to 30 days. A job outside that window is reported as not recorded, not reconstructed from a neighbouring receipt.",
  },
]

const headerFacts = computed(() => {
  const parts = [`window · last 30 days`, `contract ${EVIDENCE_DELETIONS_CONTRACT}`]
  return parts.join(" · ")
})

const requestMeta = computed(() => evidenceFailureMeta(failure.value, EVIDENCE_DELETIONS_CONTRACT))
const requestId = computed(() => operatorRequestId(props.error))

function copyRequestId(): void {
  const id = requestId.value
  if (!id || !import.meta.client) return
  void navigator.clipboard?.writeText(id)
}

function proofLabel(proof: ReceiptProof): string {
  if (proof.kind === "contract") return proof.contract
  if (proof.kind === "proposed") return `Proposed contract · ${proof.contract}`
  return `not covered · needs ${proof.contract}`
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
      :coverage="headerFacts"
      :observed="deletions?.observed_at ?? null"
      :request="failure?.requestId ?? null"
      :notes="aboutNotes"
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
        <IxProposedChip v-if="detail" :subject="PROPOSED_ERASURE_DETAIL_CONTRACT" />
        <span v-if="job">requested {{ formatGovernStamp(job.created_at) }}</span>
        <span v-else class="font-mono">{{ headerFacts }}</span>
      </div>
      <template #actions>
        <button type="button" class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs" @click="emit('refresh')">
          <RefreshCw :size="13" :stroke-width="2" aria-hidden="true" />
          Re-read
        </button>
      </template>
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
        <NuxtLink v-if="!job && !loading" to="/evidence" class="ix-button-secondary">Open Evidence</NuxtLink>
      </template>
    </IxVerdict>

    <template v-if="!unavailable && authStatus === null && job">
      <div class="grid min-w-0 gap-4 xl:grid-cols-[1.3fr_1fr]">
        <IxPanel title="Erasure steps" sub="one row per store, plus the request and the seal">
          <EvidenceSkeleton v-if="loading" :rows="5" label="Reading the erasure receipts" />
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
              <IxSourceLabel :source="proofLabel(step.proof)" prefix="proof" class="w-full pl-6 xl:w-auto xl:pl-0" />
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
              label="Scope of the erasure"
            />
            <div v-else class="flex flex-col gap-2">
              <IxNotExposed
                v-for="row in scope"
                :key="row.label"
                :label="row.label"
                reason="the erasure job row carries no scope count"
                :source="row.contract"
              />
            </div>
            <IxSourceLabel
              :source="detail ? PROPOSED_ERASURE_DETAIL_CONTRACT : EVIDENCE_DELETIONS_CONTRACT"
              class="mt-2"
            />
            <p class="mt-2 text-[0.6875rem] leading-4 text-fg-3">
              <span class="font-medium text-fg-2">Why ·</span> an erasure record names what was deleted, never the deleted
              content, so no excerpt appears on a receipt.
            </p>
          </IxPanel>

          <IxPanel title="Tombstone and version fence">
            <ul v-if="fenceKnown.length" class="flex flex-col">
              <li
                v-for="row in fenceKnown"
                :key="`fence-${row.label}`"
                class="flex flex-wrap items-center gap-2 border-t border-line-subtle py-2 first:border-t-0 first:pt-0"
              >
                <span class="w-[9rem] shrink-0 text-xs text-fg-3">{{ row.label }}</span>
                <span class="min-w-0 flex-1 truncate text-right font-mono text-xs text-fg-1">{{ row.value }}</span>
                <IxSourceLabel :source="proofLabel(row.proof)" prefix="proof" class="w-full justify-end" />
              </li>
            </ul>
            <div v-if="fenceMissing.length" class="mt-2 flex flex-col gap-2">
              <IxNotExposed
                v-for="row in fenceMissing"
                :key="`nc-${row.label}`"
                :label="row.label"
                reason="no contract carries this for an erasure job"
                :source="row.proof.contract"
              />
            </div>
            <p v-if="!fenceKnown.length && !fenceMissing.length" class="text-xs text-fg-3">
              The deletion record was not read, so no fence state is claimed.
            </p>
          </IxPanel>

          <IxPanel title="What an operator can do">
            <div class="flex items-start gap-2.5 text-xs leading-5 text-fg-2">
              <Ban :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 text-fg-3" aria-hidden="true" />
              <span>
                The console is read-only. Re-run the erasure from the control plane, then re-read this receipt. The receipt
                seals once every store reports <span class="font-mono">verified absent</span>.
              </span>
            </div>
          </IxPanel>
        </div>
      </div>

      <IxPanel title="Not covered by this receipt" sub="fields the design shows that no contract answers for this job">
        <div v-if="notCovered.length" class="flex flex-col gap-2">
          <IxNotExposed
            v-for="row in notCovered"
            :key="row.label"
            :label="row.label"
            reason="no served contract carries it for an erasure job"
            :source="row.contract"
          />
        </div>
        <p v-else class="text-xs text-fg-3">
          Every field this receipt shows is proved by a live contract or a labelled proposed one.
        </p>
        <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
          {{ formatGovernNumber(notCovered.length) }} field(s) are listed as not covered. A receipt that hid them would read as
          complete when it is not.
        </p>
      </IxPanel>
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
        <button v-if="requestId" type="button" class="ix-button-secondary" @click="copyRequestId">
          Copy request id
        </button>
      </template>
    </IxVerdict>
  </div>
</template>
