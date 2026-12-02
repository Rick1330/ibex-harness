import { readFileSync, readdirSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

import { V2_FIXTURE_CONTRACTS, V2_FIXTURE_FILES } from "../app/lib/preview-fixtures"
import { fixtures } from "../app/lib/v2-fixtures"
import { parseAuditLogFixture } from "../app/lib/audit-content"
import {
  ProposedAuditLogRow,
  ProposedContentModeState,
  ProposedConversation,
  ProposedCost,
  ProposedDirectiveBody,
  ProposedDirectiveDiff,
  ProposedMemoryContent,
  ProposedMemoryEvent,
  ProposedMemoryLineage,
  ProposedRetrieval,
  ProposedTimeRangeState,
  ProposedTimeseries,
} from "../app/lib/v2-contracts"

const root = path.resolve(import.meta.dirname, "..")
const fixturesDir = path.join(root, "app/lib/v2-fixtures")
const contractsDir = path.join(root, "app/lib/v2-contracts")
const read = (dir: string, file: string): string => readFileSync(path.join(dir, file), "utf8")

const SEEDED_DEV_ORG = "00000000-0000-0000-0000-000000000001"

describe("v2 proposed contracts", () => {
  it("names every schema as proposed", () => {
    for (const file of readdirSync(contractsDir).filter((entry) => entry.endsWith(".ts") && entry !== "index.ts")) {
      const source = read(contractsDir, file)
      const exported = [...source.matchAll(/export (?:const|type|function) ([A-Za-z0-9_]+)/g)].map((match) => match[1]!)
      expect(exported.length, `${file} exports nothing`).toBeGreaterThan(0)
      for (const name of exported) {
        expect(name, `${file} exports ${name} without the Proposed prefix`).toMatch(/^Proposed|^proposedPage$/)
      }
    }
  })

  it("states in every contract module that no route serves it yet", () => {
    for (const file of readdirSync(contractsDir).filter((entry) => entry.endsWith(".ts") && entry !== "index.ts")) {
      expect(read(contractsDir, file), `${file} must carry the proposed-contract header`).toContain(
        "PROPOSED CONTRACT",
      )
    }
  })

  it("registers every v2 fixture module", () => {
    const actual = readdirSync(fixturesDir)
      .filter((file) => file.endsWith(".ts"))
      .sort()
    expect(actual).toEqual([...V2_FIXTURE_FILES].sort())
  })

  it("maps every fixture module to a proposed contract module that exists", () => {
    const contracts = readdirSync(contractsDir)
    for (const [file, contract] of Object.entries(V2_FIXTURE_CONTRACTS)) {
      const moduleName = contract.split("/")[1] ?? ""
      expect(contracts, `${file} names a missing contract module ${contract}`).toContain(`${moduleName}.ts`)
    }
  })
})

describe("v2 fixtures conform to their proposed contracts", () => {
  const cases: Array<[string, { parse: (value: unknown) => unknown }, unknown]> = [
    ["conversation", ProposedConversation, fixtures.conversation],
    ["memory content", ProposedMemoryContent, fixtures.memoryContent],
    ["memory lineage", ProposedMemoryLineage, fixtures.memoryLineage],
    ["content mode state", ProposedContentModeState, fixtures.contentModeState],
    ["time range state", ProposedTimeRangeState, fixtures.timeRangeState],
    ["cost", ProposedCost, fixtures.cost],
    ["directive body", ProposedDirectiveBody, fixtures.directiveBody],
    ["directive diff", ProposedDirectiveDiff, fixtures.directiveDiff],
    ["timeseries", ProposedTimeseries, fixtures.sessionsTimeseries],
  ]

  it.each(cases)("parses %s", (_name, schema, value) => {
    expect(schema.parse(value)).toEqual(value)
  })

  it("parses every memory event and retrieval", () => {
    for (const event of fixtures.memoryEvents) {
      expect(ProposedMemoryEvent.parse(event)).toEqual(event)
    }
    for (const retrieval of fixtures.retrievals) {
      expect(ProposedRetrieval.parse(retrieval)).toEqual(retrieval)
    }
  })

  it("parses both audit fixtures against the one canonical audit contract", () => {
    for (const entry of fixtures.auditEntries) {
      expect(ProposedAuditLogRow.parse(entry)).toEqual(entry)
    }
    const preview = parseAuditLogFixture()
    expect(preview.entries.length).toBeGreaterThan(0)
    for (const entry of preview.entries) {
      expect(ProposedAuditLogRow.parse(entry)).toEqual(entry)
    }
  })

  it("rejects a fixture that drifts from its schema", () => {
    const broken = { ...fixtures.memoryContent, confidence: 1.4 }
    expect(ProposedMemoryContent.safeParse(broken).success).toBe(false)
  })
})

describe("v2 fixture hygiene", () => {
  it("carries no real tenant identifier", () => {
    for (const file of V2_FIXTURE_FILES) {
      const source = read(fixturesDir, file)
      expect(source, `${file} uses the seeded development org`).not.toContain(SEEDED_DEV_ORG)
      expect(source, `${file} uses a workspace-style tenant id`).not.toContain("org_ws_")
    }
  })

  it("uses the board's organization and agent vocabulary", () => {
    expect(fixtures.conversation.agent_id).toBe("agt_support_concierge")
    expect(fixtures.conversation.session_id.startsWith("7c3f9e21")).toBe(true)
    expect(fixtures.memoryContent.memory_id).toBe("mem_d2f79fa2")
  })

  it("keeps the org default honest while showing the design's capture override", () => {
    expect(fixtures.contentModeState.org_default).toBe("metadata_only")
    expect(fixtures.contentModeState.agent_overrides.agt_support_concierge).toBe("full_content")
    expect(fixtures.contentModeState.reveal_audited).toBe(true)
    expect(fixtures.contentModeState.pii_redacted).toBe(true)
    expect(fixtures.conversation.content_mode).toBe("full_content")
    expect(fixtures.timeRangeState.live).toBe(false)
  })

  it("names redacted field paths without leaking values", () => {
    const redacted = fixtures.auditEntries.flatMap((entry) => entry.redacted_fields)
    expect(redacted).toContain("source_excerpt")
    for (const field of redacted) {
      expect(field, "a redacted field must be a path, not a value").toMatch(/^[a-z_]+(\.[a-z_]+)*$/)
    }
  })
})
