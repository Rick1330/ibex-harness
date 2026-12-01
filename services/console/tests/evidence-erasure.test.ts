import { describe, expect, it } from "vitest"

import { OperatorEvidenceDeletionsSchema } from "../shared/operator/contracts"
import { proposedErasureDetailsFixture } from "../app/lib/evidence-content"
import {
  findErasureJob,
  receiptFenceRows,
  receiptNotCovered,
  receiptRows,
  receiptScopeRows,
  receiptStoreStatus,
  receiptVerdict,
} from "../app/lib/evidence-erasure"

const JOB_ID = "7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f"

function deletions(
  receipts: Array<{ store: string; status: string; verified_absent_at: string | null }>,
  status?: string,
) {
  return OperatorEvidenceDeletionsSchema.parse({
    schema_version: "operator.evidence.deletions.v1",
    range: "30d",
    window_start: "2026-11-01T00:00:00Z",
    window_end: "2026-11-30T12:00:00Z",
    observed_at: "2026-11-30T12:00:05Z",
    tombstones: {
      events: { forgotten: 12, expired: 31, purged: 9 },
      pending: 3,
      oldest_pending_at: "2026-11-30T08:30:00Z",
      last_event_at: "2026-11-30T11:10:00Z",
      tombstoned_memories: 52,
    },
    erasures: { pending: 0, running: 0, succeeded: 1, failed: 1, hold_blocked: 0 },
    jobs: [
      {
        id: JOB_ID,
        status: status ?? (receipts.some((receipt) => receipt.status === "failed") ? "failed" : "succeeded"),
        created_at: "2026-11-20T09:02:00Z",
        finished_at: "2026-11-20T09:04:00Z",
        receipts,
      },
    ],
    jobs_truncated: false,
    audit: {
      entries: 1204,
      first_seq: 1,
      last_seq: 1204,
      continuity_ok: true,
      broken_at_seq: null,
      last_row_hash: "sha256:9f2c4a1f0b3d",
    },
  })
}

const DETAIL = proposedErasureDetailsFixture[0]!

describe("erasure receipt steps", () => {
  it("frames the request and the seal around one row per store", () => {
    const job = findErasureJob(
      deletions([
        { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
        { store: "clickhouse", status: "failed", verified_absent_at: null },
      ]),
      JOB_ID,
    )
    const rows = receiptRows({ job, detail: DETAIL, jobId: JOB_ID })
    expect(rows.map((row) => row.label)).toEqual([
      "Request received",
      "Postgres · verified absent",
      "ClickHouse · failed",
      "Receipt sealed",
    ])
    expect(rows[0]?.proof).toEqual({ kind: "proposed", contract: "operator.evidence.erasure.detail.v1" })
    expect(rows[1]?.proof).toEqual({ kind: "contract", contract: "operator.evidence.deletions.v1" })
    expect(rows[3]?.tone).toBe("crit")
    expect(rows[3]?.detail).toContain("not confirmed")
  })

  it("seals only when every deployed store verified", () => {
    const job = findErasureJob(
      deletions([
        { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
        { store: "redis", status: "not_applicable", verified_absent_at: null },
      ]),
      JOB_ID,
    )
    const rows = receiptRows({ job, detail: null, jobId: JOB_ID })
    expect(rows.at(-1)?.label).toBe("Receipt sealed")
    expect(rows.at(-1)?.tone).toBe("ok")
    expect(rows[0]?.proof).toEqual({ kind: "contract", contract: "operator.evidence.deletions.v1" })
  })

  it("states the seal in the store's own plural", () => {
    // The sentence moved into named helpers when the ternary chain was split;
    // its singular and plural forms are reader-facing, so both are pinned.
    const single = findErasureJob(
      deletions([{ store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" }]),
      JOB_ID,
    )
    expect(receiptRows({ job: single, detail: null, jobId: JOB_ID }).at(-1)?.detail).toBe(
      "every one of 1 deployed store reported the subject absent",
    )

    const pair = findErasureJob(
      deletions([
        { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
        { store: "redis", status: "verified", verified_absent_at: "2026-11-20T09:02:21Z" },
      ]),
      JOB_ID,
    )
    expect(receiptRows({ job: pair, detail: null, jobId: JOB_ID }).at(-1)?.detail).toBe(
      "every one of 2 deployed stores reported the subject absent",
    )
  })

  it("waits on a store that has not answered", () => {
    const job = findErasureJob(
      deletions([
        { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
        { store: "clickhouse", status: "pending", verified_absent_at: null },
      ]),
      JOB_ID,
    )
    expect(receiptRows({ job, detail: null, jobId: JOB_ID }).at(-1)).toMatchObject({
      tone: "warn",
      detail: "waiting for 1 store",
    })
    expect(receiptStoreStatus(job)).toEqual({ verified: 1, pending: 1, failed: 0, notApplicable: 0 })
  })

  it("returns no row for a job the window does not hold", () => {
    expect(findErasureJob(deletions([]), "missing")).toBeNull()
    expect(receiptRows({ job: null, detail: null, jobId: "missing" })).toEqual([])
  })
})

describe("what the receipt covers", () => {
  it("reads the scope from the proposed detail, and says so", () => {
    expect(receiptScopeRows(DETAIL).map((row) => [row.label, row.value])).toEqual([
      ["Sessions", "3"],
      ["Memories", "14"],
      ["Vectors", "14"],
      ["Analytics rows", "212 pending"],
    ])
    expect(receiptScopeRows(null).every((row) => row.value === null)).toBe(true)
  })

  it("proves the ledger from the contract and leaves the fence version unproved", () => {
    const fence = receiptFenceRows({ deletions: deletions([]), detail: null })
    expect(fence.map((row) => [row.label, row.proof.kind])).toEqual([
      ["Audit continuity", "contract"],
      ["Ledger head", "contract"],
      ["Fence version", "none"],
    ])
    expect(receiptFenceRows({ deletions: deletions([]), detail: DETAIL })[2]?.proof.kind).toBe("proposed")
  })

  it("lists the fields no contract answers", () => {
    expect(receiptNotCovered(null).map((row) => row.label)).toEqual([
      "Subject identifier",
      "Subject-facing receipt document",
      "Per-store duration",
    ])
    expect(receiptNotCovered(DETAIL).map((row) => row.label)).toEqual([
      "Subject-facing receipt document",
      "Per-store duration",
    ])
  })
})

describe("receipt verdict", () => {
  it("reports a failed store, a blocked hold and a sealed success", () => {
    expect(
      receiptVerdict({
        job: findErasureJob(deletions([{ store: "clickhouse", status: "failed", verified_absent_at: null }]), JOB_ID),
        jobId: JOB_ID,
        loading: false,
        authIssue: false,
        failed: false,
        deletionsRead: true,
      }).title,
    ).toBe("Erasure failed in a store")
    expect(
      receiptVerdict({
        job: { ...deletions([]).jobs[0]!, status: "hold_blocked" },
        jobId: JOB_ID,
        loading: false,
        authIssue: false,
        failed: false,
        deletionsRead: true,
      }).title,
    ).toBe("Erasure blocked by a legal hold")
    expect(
      receiptVerdict({
        job: findErasureJob(deletions([{ store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" }]), JOB_ID),
        jobId: JOB_ID,
        loading: false,
        authIssue: false,
        failed: false,
        deletionsRead: true,
      }).tone,
    ).toBe("healthy")
  })

  it("does not reconstruct a job outside the window", () => {
    const verdict = receiptVerdict({
      job: null,
      jobId: "missing",
      loading: false,
      authIssue: false,
      failed: false,
      deletionsRead: true,
    })
    expect(verdict.title).toBe("This erasure is not in the recorded window")
  })

  /**
   * A receipt is the store's answer. A job with no receipt has not been answered
   * by anybody, and a job that is still queued or running has not finished
   * asking — neither can be reported as sealed. The old verdict counted only
   * pending and failed receipts, so `status: "pending"` with `receipts: []` had
   * both at zero and read as "every deployed store reported the subject absent".
   */
  function verdictFor(receipts: Array<{ store: string; status: string; verified_absent_at: string | null }>, status?: string) {
    const job = findErasureJob(deletions(receipts, status), JOB_ID)
    return {
      verdict: receiptVerdict({
        job,
        jobId: JOB_ID,
        loading: false,
        authIssue: false,
        failed: false,
        deletionsRead: true,
      }),
      seal: receiptRows({ job, detail: null, jobId: JOB_ID }).at(-1),
    }
  }

  it("never seals a job that has not been asked yet", () => {
    const { verdict, seal } = verdictFor([], "pending")
    expect(verdict.tone).not.toBe("healthy")
    expect(verdict.title).toBe("Erasure is still running")
    expect(verdict.body).toContain("has not finished")
    expect(seal).toMatchObject({ label: "Receipt sealed", tone: "warn", detail: "the job has not finished" })
  })

  it("does not seal a running job whose stores have all answered", () => {
    const { verdict, seal } = verdictFor(
      [{ store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" }],
      "running",
    )
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("Erasure is still running")
    expect(seal).toMatchObject({ label: "Receipt sealed", tone: "warn" })
  })

  it("waits on the store that has not answered", () => {
    const { verdict, seal } = verdictFor([
      { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
      { store: "clickhouse", status: "pending", verified_absent_at: null },
    ])
    expect(verdict.title).toBe("Erasure is still running")
    expect(verdict.body).toContain("not answered yet")
    expect(seal).toMatchObject({ tone: "warn", detail: "waiting for 1 store" })
  })

  it("seals a finished job when every deployed store verified", () => {
    const { verdict, seal } = verdictFor([
      { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
      { store: "clickhouse", status: "verified", verified_absent_at: "2026-11-20T09:02:25Z" },
      { store: "redis", status: "not_applicable", verified_absent_at: null },
    ])
    expect(verdict.tone).toBe("healthy")
    expect(verdict.title).toBe("Every deployed store reported the subject absent")
    expect(seal).toMatchObject({
      tone: "ok",
      detail: "every one of 2 deployed stores reported the subject absent",
    })
  })

  it("keeps a failed store open, and says so on the seal row too", () => {
    const { verdict, seal } = verdictFor([
      { store: "postgres", status: "verified", verified_absent_at: "2026-11-20T09:02:20Z" },
      { store: "clickhouse", status: "failed", verified_absent_at: null },
    ])
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("Erasure failed in a store")
    expect(seal).toMatchObject({ tone: "crit" })
    expect(seal?.detail).toContain("not confirmed")
  })

  it("does not seal a finished job that returned no receipt at all", () => {
    const { verdict, seal } = verdictFor([], "succeeded")
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("Erasure is not sealed")
    expect(seal).toMatchObject({ tone: "warn", detail: "no deployed store has reported the subject absent" })
  })

  it("does not seal on receipts from stores the deployment does not run", () => {
    // A `not_applicable` receipt says "this deployment has no such store", which
    // is not evidence that the subject is absent. Sealing needs at least one
    // deployed store to have answered, so the row keeps the rule it always had
    // (`deployed > 0`) and the verdict now agrees with it instead of claiming a
    // seal over an empty set.
    const { verdict, seal } = verdictFor([{ store: "objectstore", status: "not_applicable", verified_absent_at: null }])
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("Erasure is not sealed")
    expect(seal).toMatchObject({ tone: "warn", detail: "no deployed store has reported the subject absent" })
  })
})
