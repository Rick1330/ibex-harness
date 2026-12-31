import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

import {
  assertEvidenceSanitized,
  forbidEvidenceValue,
  setMutationEvidenceBase,
  writeMutationEvidence,
} from "../e2e/real-agent-mutation"

const RUN_ID = "11111111-1111-4111-8111-111111111111"
const ORG_ID = "22222222-2222-4222-8222-222222222222"
const USER_ID = "33333333-3333-4333-8333-333333333333"
const AGENT_ID = "44444444-4444-4444-8444-444444444444"
const PAT = "ibex_pat_01234567-89ab-4cde-8f01-23456789abcd_secretvalue"
const TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
const TOTP_URI = `otpauth://totp/ibex:alpha?secret=${TOTP_SECRET}&issuer=ibex`

describe("assertEvidenceSanitized", () => {
  it("accepts evidence that carries only statuses and metadata", () => {
    const payload = {
      runId: RUN_ID,
      runStatus: "complete",
      counts: { entries: 3 },
    }
    expect(() =>
      assertEvidenceSanitized(payload, [ORG_ID, PAT, TOTP_SECRET, "123456"]),
    ).not.toThrow()
  })

  it("rejects evidence containing a tenant identifier, secret, or submitted code", () => {
    const forbidden = [ORG_ID, USER_ID, AGENT_ID, PAT, TOTP_URI, TOTP_SECRET, "123456"]
    for (const value of forbidden) {
      expect(() => assertEvidenceSanitized({ leak: value }, forbidden)).toThrow(
        /forbidden identifier or secret/,
      )
    }
  })

  it("ignores values shorter than a TOTP code", () => {
    expect(() => assertEvidenceSanitized({ count: 42 }, ["42"])).not.toThrow()
  })
})

describe("writeMutationEvidence", () => {
  it("keeps only the run id and refuses a payload carrying a state secret", () => {
    const directory = mkdtempSync(join(tmpdir(), "ibex-evidence-guard-"))
    const previousStateDir = process.env.IBEX_REAL_STATE_DIR
    const previousEvidenceFile = process.env.IBEX_REAL_EVIDENCE_FILE
    try {
      const patFile = join(directory, "alpha.pat")
      const uriFile = join(directory, "alpha.totp.uri")
      writeFileSync(patFile, `${PAT}\n`)
      writeFileSync(uriFile, `${TOTP_URI}\n`)
      writeFileSync(
        join(directory, "state.json"),
        JSON.stringify({
          runId: RUN_ID,
          baseURL: "https://127.0.0.1:3284",
          tenants: [
            { key: "alpha", orgId: ORG_ID, userId: USER_ID, agentId: AGENT_ID, patFile, totpUriFile: uriFile },
          ],
        }),
      )
      const evidenceFile = join(directory, "evidence.json")
      process.env.IBEX_REAL_STATE_DIR = directory
      process.env.IBEX_REAL_EVIDENCE_FILE = evidenceFile

      forbidEvidenceValue("654321")
      writeMutationEvidence()
      const written = readFileSync(evidenceFile, "utf8")
      expect(written).toContain(RUN_ID)
      const forbidden = [ORG_ID, USER_ID, AGENT_ID, PAT, TOTP_SECRET, TOTP_URI, "654321"]
      for (const value of forbidden) {
        expect(written.includes(value)).toBe(false)
      }

      setMutationEvidenceBase({ leakedOrgId: ORG_ID })
      expect(() => writeMutationEvidence()).toThrow(/forbidden identifier or secret/)
    } finally {
      if (previousStateDir === undefined) delete process.env.IBEX_REAL_STATE_DIR
      else process.env.IBEX_REAL_STATE_DIR = previousStateDir
      if (previousEvidenceFile === undefined) delete process.env.IBEX_REAL_EVIDENCE_FILE
      else process.env.IBEX_REAL_EVIDENCE_FILE = previousEvidenceFile
      rmSync(directory, { recursive: true, force: true })
    }
  })
})
