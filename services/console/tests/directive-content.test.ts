import { describe, expect, it } from "vitest"

import {
  DIRECTIVE_CONTENT_CONTRACT,
  directiveCoverage,
  directiveDiffLines,
  proposedDiffTitle,
  proposedDirectiveMismatch,
  readableDirectiveText,
} from "../app/lib/directive-content"
import { ProposedDirectiveBody, ProposedDirectiveDiff } from "../app/lib/v2-contracts"
import { directiveBodyFixture, directiveDiffFixture } from "../app/lib/v2-fixtures/directive"
import { OperatorDirectiveDetailSchema } from "../shared/operator/contracts"
import type { PublicOperatorDirectiveDetail } from "../shared/operator/public"

const DIRECTIVE = "11111111-1111-4111-8111-111111111111"

const body = ProposedDirectiveBody.parse(directiveBodyFixture)
const diff = ProposedDirectiveDiff.parse(directiveDiffFixture)

const live = OperatorDirectiveDetailSchema.parse({
  id: DIRECTIVE,
  agent_id: "22222222-2222-4222-8222-222222222222",
  agent_name: "Support triage",
  agent_slug: "support-triage",
  is_active: true,
  injection_mode: "system_first",
  active_version_num: 14,
  version_count: 14,
  last_version_at: "2026-11-20T09:12:00.000Z",
  updated_at: "2026-11-20T09:12:00.000Z",
  versions: [
    {
      version_num: 14,
      content_digest: "abcdef012345",
      content_bytes: 2048,
      created_by: null,
      created_at: "2026-11-20T09:12:00.000Z",
      is_live: true,
    },
    {
      version_num: 13,
      content_digest: "fedcba543210",
      content_bytes: 1980,
      created_by: null,
      created_at: "2026-11-01T09:12:00.000Z",
      is_live: false,
    },
  ],
  versions_truncated: false,
  usage: [],
  usage_truncated: false,
  usage_total_sessions: 0,
  usage_range: "7d",
  usage_window_start: "2026-11-13T09:12:00.000Z",
  observed_at: "2026-11-20T12:00:00.000Z",
  active_version_missing: false,
})

/** The fixture's own record, so coverage can be true. */
const covered: PublicOperatorDirectiveDetail = {
  ...live,
  id: body.directive_id,
  agent_id: body.agent_id,
}

describe("proposed directive contract", () => {
  it("parses the fixture against the proposed schema", () => {
    expect(body.text_captured).toBe(true)
    expect(diff.to_version).toBe("v14")
    // The fixture's own counters must match the lines it renders, so no caller
    // has to recompute them and disagree with the printed figure.
    const addedLines = diff.lines.filter((line) => line.kind === "added").length
    const removedLines = diff.lines.filter((line) => line.kind === "removed").length
    expect(diff.added).toBe(addedLines)
    expect(diff.removed).toBe(removedLines)
    expect(proposedDiffTitle(diff)).toBe("v13 → v14")
  })

  it("covers the record and the version pair only when both ids and versions match", () => {
    expect(directiveCoverage(body, diff, null, null)).toEqual({
      coversRecord: false,
      coversPair: false,
      pair: null,
    })

    const exact = directiveCoverage(body, diff, covered, { from: 13, to: 14 })
    expect(exact).toEqual({ coversRecord: true, coversPair: true, pair: { from: 13, to: 14 } })
    expect(proposedDirectiveMismatch(body, diff, covered, exact)).toBeNull()

    // Same versions, different record: the pair alone is not coverage.
    const otherRecord = directiveCoverage(body, diff, live, { from: 13, to: 14 })
    expect(otherRecord.coversRecord).toBe(false)
    expect(otherRecord.coversPair).toBe(false)

    // Same record, a different pair: the text is not this comparison.
    const otherPair = directiveCoverage(body, diff, covered, { from: 12, to: 13 })
    expect(otherPair.coversRecord).toBe(true)
    expect(otherPair.coversPair).toBe(false)
  })

  it("says whose record the fixture models, with this record's own numbers", () => {
    const coverage = directiveCoverage(body, diff, live, { from: 13, to: 14 })
    const mismatch = proposedDirectiveMismatch(body, diff, live, coverage)
    expect(mismatch).toContain(DIRECTIVE_CONTENT_CONTRACT)
    expect(mismatch).toContain(`${body.directive_id} · v13 → v14`)
    expect(mismatch).toContain("not this directive's v13 → v14")
    expect(proposedDirectiveMismatch(body, diff, null, coverage)).toBeNull()
  })

  it("reports uncaptured text as absent rather than empty", () => {
    expect(readableDirectiveText(body).text).toBe(body.text)
    expect(readableDirectiveText({ ...body, text_captured: false })).toEqual({
      text: null,
      reason: "not captured: the capture policy stored no instruction text for this version",
    })
    expect(readableDirectiveText({ ...body, text_captured: true, text: "   " }).text).toBeNull()
  })

  it("spells each diff line out for a screen reader", () => {
    const lines = directiveDiffLines(diff)
    expect(lines.map((line) => `${line.sign}${line.label}`)).toEqual([
      " unchanged",
      " unchanged",
      "−removed",
      "+added",
      "+added",
    ])
    expect(lines[2]?.left).toBe(3)
    expect(lines[2]?.right).toBeNull()
  })
})
