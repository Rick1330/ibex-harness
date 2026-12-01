import { formatGovernNumber } from "@/lib/govern-format"
import type { DeletionStore, ErasureStatus, OperatorEvidenceDeletions, ReceiptStatus } from "~~/shared/operator/contracts"
import { EVIDENCE_DELETIONS_CONTRACT } from "@/lib/evidence-read"
import { PROPOSED_ERASURE_DETAIL_CONTRACT, type ProposedErasureDetail } from "@/lib/evidence-content"

/**
 * View model for `/evidence/erasure/:receiptId` (board 36).
 *
 * This is the one page in the design that is a *receipt*: every row must say
 * which contract proves it. Three kinds of row exist and they never look alike:
 *
 * - `contract`: a live field of `operator.evidence.deletions.v1`, labelled with
 *   the contract and the timestamp it was recorded at;
 * - `proposed`: a field a served erasure-detail route would carry, rendered
 *   with the "Proposed contract" marker and named as such;
 * - `none`: a field neither serves, rendered as a dashed "not covered" row that
 *   names the contract that would be needed. It never renders a placeholder
 *   number.
 *
 * The route parameter is an erasure job id. The window read returns at most 20
 * jobs, so a job outside the window is reported as not recorded there rather
 * than reconstructed from neighbouring rows.
 */

export const ERASURE_STORE_LABELS: Record<DeletionStore, string> = {
  postgres: "Postgres",
  clickhouse: "ClickHouse",
  redis: "Redis",
  objectstore: "Object store",
}

/** What each store's receipt means, in the store's own words. */
export const ERASURE_STORE_ACTIONS: Record<DeletionStore, string> = {
  postgres: "Memories and sessions deleted",
  clickhouse: "Analytics rows deleted",
  redis: "Cache keys purged",
  objectstore: "Archived objects deleted",
}

export const ERASURE_STATUS_LABELS: Record<ErasureStatus, string> = {
  pending: "queued",
  running: "running",
  succeeded: "succeeded",
  failed: "failed",
  hold_blocked: "hold blocked",
}

export const ERASURE_STATUS_TONE: Record<ErasureStatus, "ok" | "warn" | "crit" | "neutral"> = {
  pending: "warn",
  running: "neutral",
  succeeded: "ok",
  failed: "crit",
  hold_blocked: "crit",
}

export type ErasureReceiptRow = {
  store: string
  state: string
  stateTone: "ok" | "warn" | "crit" | "neutral"
  at: string | null
}

export const RECEIPT_STATE_LABELS: Record<ReceiptStatus, string> = {
  pending: "pending",
  verified: "verified absent",
  failed: "failed",
  not_applicable: "not applicable",
}

export const RECEIPT_STATE_TONE: Record<ReceiptStatus, ErasureReceiptRow["stateTone"]> = {
  pending: "warn",
  verified: "ok",
  failed: "crit",
  not_applicable: "neutral",
}

export type ReceiptProof =
  | { kind: "contract"; contract: string }
  | { kind: "proposed"; contract: string }
  | { kind: "none"; contract: string }

export type ReceiptRow = {
  id: string
  label: string
  detail: string
  at: string | null
  tone: "ok" | "warn" | "crit" | "neutral"
  proof: ReceiptProof
}

export type ErasureJob = OperatorEvidenceDeletions["jobs"][number]

export function findErasureJob(deletions: OperatorEvidenceDeletions | null, jobId: string): ErasureJob | null {
  if (!deletions) return null
  return deletions.jobs.find((job) => job.id === jobId) ?? null
}

export type StoreReceiptCounts = { verified: number; pending: number; failed: number; notApplicable: number }

/** The seal decision, with the counts and job state it was derived from. */
export type ErasureSeal = {
  counts: StoreReceiptCounts
  /** Stores that returned a receipt at all. */
  deployed: number
  /** The job is queued or running: it has not asked every store yet. */
  running: boolean
  sealed: boolean
}

export function receiptStoreStatus(job: ErasureJob | null): StoreReceiptCounts {
  const counts: StoreReceiptCounts = { verified: 0, pending: 0, failed: 0, notApplicable: 0 }
  for (const receipt of job?.receipts ?? []) {
    if (receipt.status === "verified") counts.verified += 1
    else if (receipt.status === "pending") counts.pending += 1
    else if (receipt.status === "failed") counts.failed += 1
    else counts.notApplicable += 1
  }
  return counts
}

/** What a receipt state means, after the store's own action. */
const RECEIPT_STATE_DETAIL: Record<ReceiptStatus, string> = {
  verified: "the store reported the subject absent",
  failed: "the store did not confirm; the receipt is not sealed",
  pending: "the store has not answered yet",
  not_applicable: "this deployment does not run this store",
}

function storeRow(store: DeletionStore, status: ReceiptStatus, at: string | null): ReceiptRow {
  const action = ERASURE_STORE_ACTIONS[store]
  const state = RECEIPT_STATE_LABELS[status]
  return {
    id: `store-${store}`,
    label: `${ERASURE_STORE_LABELS[store]} · ${state}`,
    detail: `${action} · ${RECEIPT_STATE_DETAIL[status]}`,
    at,
    tone: RECEIPT_STATE_TONE[status],
    proof: { kind: "contract", contract: EVIDENCE_DELETIONS_CONTRACT },
  }
}

/** The request itself: the job row, or the proposed detail when it is served. */
function requestRow(job: ErasureJob, detail: ProposedErasureDetail | null): ReceiptRow {
  return {
    id: "request",
    label: "Request received",
    detail: detail
      ? `${detail.subject} · ${detail.requested_by}`
      : "the job row records the request; no subject identifier is served",
    at: job.created_at,
    tone: "ok",
    proof: detail
      ? { kind: "proposed", contract: PROPOSED_ERASURE_DETAIL_CONTRACT }
      : { kind: "contract", contract: EVIDENCE_DELETIONS_CONTRACT },
  }
}

function storesAgree(deployed: number): string {
  return `${formatGovernNumber(deployed)} deployed ${deployed === 1 ? "store" : "stores"}`
}

/**
 * What the seal row says while the receipt is open. A failure outranks a wait,
 * and a job that has not finished outranks nothing at all.
 */
function openSealDetail(seal: ErasureSeal): string {
  const { counts, running } = seal
  if (counts.failed > 0) {
    return `${formatGovernNumber(counts.failed)} ${counts.failed === 1 ? "store has" : "stores have"} not confirmed; the receipt stays open`
  }
  if (counts.pending > 0) {
    return `waiting for ${formatGovernNumber(counts.pending)} ${counts.pending === 1 ? "store" : "stores"}`
  }
  if (running) return "the job has not finished"
  return "no deployed store has reported the subject absent"
}

/**
 * Whether the receipt is sealed, and the counts the seal is derived from.
 *
 * One function answers for both the seal row and the page verdict, so the row
 * and the sentence above it cannot disagree. Sealing requires a receipt from at
 * least one deployed store, none pending, none failed, and a job that has
 * finished: a job that is still queued or running has not asked every store yet,
 * and a job with no receipts has not asked anybody.
 */
export function erasureSeal(job: ErasureJob): ErasureSeal {
  const counts = receiptStoreStatus(job)
  const deployed = counts.verified + counts.pending + counts.failed
  const running = job.status === "pending" || job.status === "running"
  return {
    counts,
    deployed,
    running,
    sealed:
      !running && deployed > 0 && counts.verified === deployed && counts.pending === 0 && counts.failed === 0,
  }
}

function sealTone(seal: ErasureSeal): ReceiptRow["tone"] {
  if (seal.sealed) return "ok"
  if (seal.counts.failed > 0) return "crit"
  return "warn"
}

function sealRow(job: ErasureJob, seal: ErasureSeal): ReceiptRow {
  return {
    id: "seal",
    label: "Receipt sealed",
    detail: seal.sealed
      ? `every one of ${storesAgree(seal.deployed)} reported the subject absent`
      : openSealDetail(seal),
    at: job.finished_at,
    tone: sealTone(seal),
    proof: { kind: "contract", contract: EVIDENCE_DELETIONS_CONTRACT },
  }
}

/**
 * The board's "one row per store" list, plus the two rows that frame it:
 * the request itself and the seal.
 *
 * The seal is derived, and says so: it is sealed only when the job has finished,
 * at least one receipt exists, and every deployed store returned `verified`. A
 * `not_applicable` store does not block a seal; it is a store this deployment
 * does not run.
 */
export function receiptRows(input: {
  job: ErasureJob | null
  detail: ProposedErasureDetail | null
  jobId: string
}): ReceiptRow[] {
  const { job, detail } = input
  if (!job) return []

  const seal = erasureSeal(job)

  const rows: ReceiptRow[] = [requestRow(job, detail)]
  for (const receipt of job.receipts) {
    rows.push(storeRow(receipt.store, receipt.status, receipt.verified_absent_at))
  }
  rows.push(sealRow(job, seal))
  return rows
}

export type ReceiptScopeRow = {
  label: string
  value: string | null
  contract: string
}

/** "What was affected": served by the proposed erasure detail, or not covered. */
export function receiptScopeRows(detail: ProposedErasureDetail | null): ReceiptScopeRow[] {
  const contract = PROPOSED_ERASURE_DETAIL_CONTRACT
  const value = (read: (entry: ProposedErasureDetail) => number | null): string | null =>
    detail ? formatGovernNumber(read(detail) ?? 0) : null
  return [
    { label: "Sessions", value: value((entry) => entry.session_count), contract },
    { label: "Memories", value: value((entry) => entry.memory_count), contract },
    { label: "Vectors", value: value((entry) => entry.vector_count), contract },
    { label: "Analytics rows", value: analyticsRowsValue(detail), contract },
  ]
}

/**
 * The analytics loss is recorded separately from the counts: a null is the
 * contract saying "not recorded", which is not the same as zero.
 */
function analyticsRowsValue(detail: ProposedErasureDetail | null): string | null {
  if (!detail) return null
  if (detail.analytics_rows_pending === null) return "not recorded"
  return `${formatGovernNumber(detail.analytics_rows_pending)} pending`
}

export type ReceiptFenceRow = {
  label: string
  value: string
  tone: "default" | "ok" | "warn" | "crit" | "muted"
  proof: ReceiptProof
}

/**
 * The tombstone / version fence. The deletion contract proves the ledger has no
 * gaps and names the head hash; it does not carry a per-subject fence version,
 * and the erasure job row does not either, so the version is `none` unless the
 * proposed detail supplies it.
 */
export function receiptFenceRows(input: {
  deletions: OperatorEvidenceDeletions | null
  detail: ProposedErasureDetail | null
}): ReceiptFenceRow[] {
  const { deletions, detail } = input
  const rows: ReceiptFenceRow[] = []
  if (deletions) {
    rows.push(
      {
        label: "Audit continuity",
        value: deletions.audit.continuity_ok
          ? `intact · seq ${deletions.audit.first_seq ?? "?"}–${deletions.audit.last_seq ?? "?"}`
          : `broken at seq ${deletions.audit.broken_at_seq ?? "unknown"}`,
        tone: deletions.audit.continuity_ok ? "ok" : "crit",
        proof: { kind: "contract", contract: EVIDENCE_DELETIONS_CONTRACT },
      },
      {
        label: "Ledger head",
        value: deletions.audit.last_row_hash ?? "no head hash recorded",
        tone: deletions.audit.last_row_hash ? "default" : "muted",
        proof: { kind: "contract", contract: EVIDENCE_DELETIONS_CONTRACT },
      },
    )
  }
  rows.push(
    detail?.fence_version
      ? {
          label: "Fence version",
          value: String(detail.fence_version),
          tone: "default",
          proof: { kind: "proposed", contract: PROPOSED_ERASURE_DETAIL_CONTRACT },
        }
      : {
          label: "Fence version",
          value: "not covered",
          tone: "muted",
          proof: { kind: "none", contract: PROPOSED_ERASURE_DETAIL_CONTRACT },
        },
  )
  return rows
}

/** The fields the receipt shows that no contract answers for this job. */
export function receiptNotCovered(detail: ProposedErasureDetail | null): Array<{ label: string; contract: string }> {
  const rows = [
    { label: "Subject identifier", covered: Boolean(detail), contract: PROPOSED_ERASURE_DETAIL_CONTRACT },
    { label: "Subject-facing receipt document", covered: false, contract: "operator.evidence.receipt.v1" },
    { label: "Per-store duration", covered: false, contract: "operator.evidence.receipt.v1" },
  ]
  return rows.filter((row) => !row.covered).map((row) => ({ label: row.label, contract: row.contract }))
}

export type ReceiptVerdict = { tone: "healthy" | "attention" | "unknown"; title: string; body: string }

export function receiptVerdict(input: {
  job: ErasureJob | null
  jobId: string
  loading: boolean
  authIssue: boolean
  failed: boolean
  deletionsRead: boolean
}): ReceiptVerdict {
  if (input.loading) {
    return { tone: "unknown", title: "Reading the deletion record", body: "Asking the operator API for this erasure." }
  }
  if (input.authIssue) {
    return {
      tone: "unknown",
      title: "The operator session cannot read this organization",
      body: "Sign in again with an account that holds metadata-read permission.",
    }
  }
  if (input.failed || !input.deletionsRead) {
    return {
      tone: "unknown",
      title: "Deletion record unavailable",
      body: "The upstream read failed. No receipt is reconstructed from another job.",
    }
  }
  if (!input.job) {
    return {
      tone: "unknown",
      title: "This erasure is not in the recorded window",
      body: `The deletion contract returns at most the latest 20 jobs in the selected window, and ${input.jobId} is not one of them. The console does not reconstruct a receipt.`,
    }
  }
  const seal = erasureSeal(input.job)
  const counts = seal.counts
  if (input.job.status === "failed" || counts.failed > 0) {
    return {
      tone: "attention",
      title: `Erasure failed in ${counts.failed > 0 ? "a store" : "the job"}`,
      body: "The job did not complete. The receipt stays open until every deployed store reports the subject absent.",
    }
  }
  if (input.job.status === "hold_blocked") {
    return {
      tone: "attention",
      title: "Erasure blocked by a legal hold",
      body: "A legal hold prevents deletion. The receipt records the block rather than a missing deletion.",
    }
  }
  if (counts.pending > 0) {
    return {
      tone: "attention",
      title: "Erasure is still running",
      body: `${formatGovernNumber(counts.pending)} ${counts.pending === 1 ? "store has" : "stores have"} not answered yet.`,
    }
  }
  if (seal.running) {
    return {
      tone: "attention",
      title: "Erasure is still running",
      body: "The job has not finished, so no receipt is sealed yet. Nothing below claims a store reported the subject absent.",
    }
  }
  if (!seal.sealed) {
    return {
      tone: "attention",
      title: "Erasure is not sealed",
      body: "The job finished without a receipt from any deployed store, so nothing proves the subject absent.",
    }
  }
  return {
    tone: "healthy",
    title: "Every deployed store reported the subject absent",
    body: "The receipt is sealed. Each row below names the contract that proves it.",
  }
}

/** The most recent erasure job in the window, or null when the window holds none. */
export function latestErasureJob(
  deletions: OperatorEvidenceDeletions | null,
): OperatorEvidenceDeletions["jobs"][number] | null {
  if (!deletions || deletions.jobs.length === 0) return null
  return [...deletions.jobs].sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at))[0] ?? null
}

/** The board-34 per-store table: one row per receipt the store returned. */
export function storeReceiptRows(job: OperatorEvidenceDeletions["jobs"][number] | null): ErasureReceiptRow[] {
  if (!job) return []
  return job.receipts.map((receipt) => ({
    store: receipt.store,
    state: RECEIPT_STATE_LABELS[receipt.status],
    stateTone: RECEIPT_STATE_TONE[receipt.status],
    at: receipt.verified_absent_at,
  }))
}
