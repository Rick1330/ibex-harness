<script setup lang="ts">
import { computed } from "vue"
import { ArrowRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import { useOperatorEvidenceSummary } from "@/composables/useOperatorData"
import { describeSessionReadFailure } from "@/lib/session-read"
import {
  DELIVERY_NODES,
  captureRows,
  evidenceVerdict,
  sessionCapture,
  useSessionDetail,
  type CaptureRow,
} from "@/lib/session-detail"
import { formatGovernClockSeconds, formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"

/**
 * The Evidence tab (board 18).
 *
 * The verdict and the per-turn capture table are read from the session record:
 * each turn's `is_complete` flag and its trace's completeness and status are the
 * only per-session evidence fields the console has.
 *
 * The delivery chain and the retention panel are *organization-wide* here: the
 * counts come from `operator.evidence.summary.v1`, which is window-scoped and has
 * no session dimension. The chain therefore states what it cannot say — the
 * per-session hop — instead of colouring five nodes from an aggregate.
 */
const read = useSessionDetail()
const session = computed(() => read.session)
const verdict = computed(() => (session.value ? evidenceVerdict(session.value) : null))
const capture = computed(() => (session.value ? sessionCapture(session.value) : null))
const rows = computed<CaptureRow[]>(() => (session.value ? captureRows(session.value, read.returnTo) : []))

const EVIDENCE_WINDOW = new URLSearchParams({ range: "7d" })
const summaryState = useOperatorEvidenceSummary(() => EVIDENCE_WINDOW)
const summary = computed(() => summaryState.data.value ?? null)
const summaryFailure = computed(() =>
  summaryState.error.value ? describeSessionReadFailure(summaryState.error.value) : null,
)
const summaryLoading = computed(() => !summary.value && !summaryFailure.value)

/** The summary read's own contract, so a failure here is not labelled as the session read. */
const EVIDENCE_CONTRACT = "operator.evidence.summary.v1"
const summaryMeta = computed(() => {
  const failure = summaryFailure.value
  if (!failure) return EVIDENCE_CONTRACT
  const parts = [EVIDENCE_CONTRACT]
  if (failure.status !== null) parts.push(String(failure.status))
  parts.push(failure.requestId ?? "request id not returned")
  return parts.join(" · ")
})

const deliveryItems = computed(() => {
  const value = summary.value
  if (!value) return []
  return [
    { label: "Pending", value: formatGovernNumber(value.delivery.pending), mono: true },
    { label: "In flight", value: formatGovernNumber(value.delivery.in_flight), mono: true },
    { label: "Delivered", value: formatGovernNumber(value.delivery.delivered), mono: true },
    { label: "Failed", value: formatGovernNumber(value.delivery.failed), mono: true },
    { label: "Poison", value: formatGovernNumber(value.delivery.poison), mono: true },
    { label: "Last delivered", value: formatGovernStamp(value.last_delivered_at), mono: true },
    { label: "Oldest unsettled", value: formatGovernStamp(value.oldest_unsettled_at), mono: true },
  ]
})

const retentionItems = computed(() => {
  const value = summary.value
  if (!value) return []
  return [
    { label: "Legal hold", value: value.legal_hold.active ? `active since ${formatGovernStamp(value.legal_hold.since)}` : "inactive", mono: true },
    {
      label: "Capture policy",
      value:
        value.capture_policy.mode === null
          ? "not set"
          : `${value.capture_policy.mode} · ${formatGovernNumber(value.capture_policy.agent_overrides)} agent overrides`,
      mono: true,
    },
  ]
})

const columns = [
  { key: "turn", header: "Turn", width: "4rem" },
  { key: "capture", header: "Capture" },
  { key: "at", header: "Captured at" },
  { key: "delivered", header: "Delivered to" },
  { key: "sequence", header: "Sequence" },
  { key: "state", header: "State" },
]

const rowKey = (row: never): string => (row as CaptureRow).key
</script>

<template>
  <div role="tabpanel" aria-label="Evidence" class="flex min-w-0 flex-col gap-4">
    <IxVerdict
      v-if="verdict"
      :tone="verdict.tone"
      eyebrow="Session evidence"
      :title="verdict.title"
      :body="verdict.body"
      :meta="verdict.meta"
    />

    <p
      v-if="session?.turns_truncated"
      class="rounded-lg border border-dashed border-line-strong px-3 py-2 text-xs leading-5 text-fg-3"
      role="note"
    >
      This read returned the first {{ formatGovernNumber(session.turns.length) }} turns only. The capture ratio above is
      over the turns that were read, not over the session's whole ledger.
    </p>

    <div class="grid min-w-0 gap-4 xl:grid-cols-2">
      <IxPanel title="Delivery chain" sub="organization window · last 7 days">
        <div class="flex flex-wrap items-center gap-1.5">
          <template v-for="(node, index) in DELIVERY_NODES" :key="node.id">
            <IxChip>{{ node.label }}</IxChip>
            <ArrowRight v-if="index < DELIVERY_NODES.length - 1" :size="13" :stroke-width="2" class="text-fg-off" aria-hidden="true" />
          </template>
        </div>

        <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
          The chain is the documented delivery path. This console can read the organization's delivery counts and the
          session's fence, but not the hop a single session took.
        </p>
        <IxNotExposed
          class="mt-2"
          label="Per-session delivery state"
          reason="the delivery counters are organization-wide and carry no session dimension"
          source="operator.evidence.summary.v1"
        />

        <div v-if="summaryLoading" class="mt-3 flex flex-col gap-1.5" aria-hidden="true">
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
        </div>
        <IxKv v-else-if="summary" class="mt-3" :items="deliveryItems" label="Organization delivery counts" />
        <div v-else class="mt-3 flex flex-col gap-2 rounded-lg border border-dashed border-line-strong px-3 py-2">
          <p class="text-xs leading-5 text-fg-2">
            The organization delivery read did not return. The session verdict above does not depend on it.
          </p>
          <p class="font-mono text-[0.6875rem] text-fg-3">{{ summaryMeta }}</p>
          <button type="button" class="ix-button-secondary h-7 w-fit px-2.5 text-xs" @click="summaryState.refresh()">
            Retry
          </button>
        </div>
      </IxPanel>

      <IxPanel title="Retention" sub="organization window · last 7 days">
        <IxKv v-if="summary" :items="retentionItems" label="Retention and policy" />
        <div v-else-if="summaryLoading" class="flex flex-col gap-1.5" aria-hidden="true">
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
        </div>
        <IxNotExposed
          class="mt-2"
          label="Retained until"
          reason="the retention horizon is not in the session or the evidence summary contract"
          source="operator.evidence.summary.v1"
        />
        <IxNotExposed
          class="mt-2"
          label="Content revealed"
          reason="an audited reveal is an audit-log event, not an evidence field"
          source="operator.audit.events.v1"
        />
      </IxPanel>
    </div>

    <IxPanel title="Per-turn capture" sub="each row opens its run" flush>
      <template #actions>
        <span v-if="capture" class="font-mono text-xs text-fg-3">{{ capture.helper }}</span>
      </template>
      <IxDataTable
        :columns="columns"
        :rows="rows"
        label="Per-turn capture, one row per recorded turn"
        :row-key="rowKey"
      >
        <template #cell-turn="{ row }">
          <span class="font-mono text-fg-1">T{{ (row as CaptureRow).turnIndex + 1 }}</span>
        </template>
        <template #cell-capture="{ row }">
          <span class="text-fg-2">{{ (row as CaptureRow).captured }}</span>
        </template>
        <template #cell-at="{ row }">
          <span class="font-mono text-[0.71875rem] text-fg-3">
            {{ formatGovernClockSeconds((row as CaptureRow).capturedAt) }}
          </span>
        </template>
        <template #cell-delivered="{ row }">
          <span class="font-mono text-[0.71875rem] text-fg-3">
            {{ (row as CaptureRow).traceId ? "sink not exposed" : "—" }}
          </span>
        </template>
        <template #cell-sequence="{ row }">
          <span class="font-mono text-[0.71875rem] text-fg-3">
            {{ (row as CaptureRow).runId ? "not exposed" : "—" }}
          </span>
        </template>
        <template #cell-state="{ row }">
          <span class="flex items-center gap-2">
            <IxBadge
              :tone="
                (row as CaptureRow).tone === 'ok'
                  ? 'ok'
                  : (row as CaptureRow).tone === 'warn'
                    ? 'warn'
                    : 'neutral'
              "
            >
              {{ (row as CaptureRow).completeness }}
            </IxBadge>
            <NuxtLink
              v-if="(row as CaptureRow).evidenceHref"
              :to="(row as CaptureRow).evidenceHref ?? '/evidence'"
              class="inline-flex items-center gap-1 rounded-sm font-mono text-[0.6875rem] text-fg-2 underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              trace
              <ArrowRight :size="11" :stroke-width="2" aria-hidden="true" />
            </NuxtLink>
          </span>
        </template>
        <template #empty>
          <span class="text-sm text-fg-3">No turn checkpoint is recorded for this session.</span>
        </template>
      </IxDataTable>
    </IxPanel>
  </div>
</template>
