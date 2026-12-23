import { spawnSync } from "node:child_process"
import { appendFileSync, cpSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"

import { describe, expect, it } from "vitest"

const consoleDir = path.resolve(import.meta.dirname, "..")
const scriptPath = path.join(consoleDir, "scripts", "check-generated-contracts.sh")
const baselineDir = path.join(consoleDir, "shared", "operator", "generated")
const TIMEOUT_MS = 60_000

function runCheck(env: NodeJS.ProcessEnv = process.env) {
  return spawnSync("bash", [scriptPath], {
    cwd: consoleDir,
    env,
    encoding: "utf8",
    timeout: TIMEOUT_MS,
  })
}

describe("generated console contracts drift check", () => {
  it("passes when committed contracts match the OpenAPI snapshot", () => {
    const result = runCheck()
    expect(result.error).toBeUndefined()
    expect(result.status, `${result.stdout}\n${result.stderr}`).toBe(0)
    expect(result.stdout).toContain("check-generated-contracts: generated Console contracts match")
  }, TIMEOUT_MS)

  it("fails with regeneration guidance when generated output drifts", () => {
    const tempRoot = mkdtempSync(path.join(tmpdir(), "ibex-console-contracts-"))
    const tempBaseline = path.join(tempRoot, "generated")
    try {
      cpSync(baselineDir, tempBaseline, { recursive: true })
      appendFileSync(path.join(tempBaseline, "zod.gen.ts"), "\n// drifted fixture\n")

      const result = runCheck({
        ...process.env,
        IBEX_CONSOLE_CONTRACT_BASELINE: tempBaseline,
      })
      expect(result.error).toBeUndefined()
      expect(result.status).not.toBe(0)
      const output = `${result.stdout}\n${result.stderr}`
      expect(output).toContain("drifted")
      expect(output).toContain("pnpm --filter @ibex/console generate:contracts")
    } finally {
      rmSync(tempRoot, { recursive: true, force: true })
    }
  }, TIMEOUT_MS)
})
