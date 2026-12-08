import { execFileSync } from "node:child_process"
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"

import {
  EXPECTED_SCENARIOS,
  cookieFlags,
  recordScenario,
  sourceIdentity,
  writeEvidence,
  type SourceIdentity,
} from "../e2e/real-auth-session"

/**
 * `cookieFlags` must read complete attribute names, never substrings. A cookie
 * carrying `SecureDisabled` or `HttpOnlyDisabled` is still not Secure/HttpOnly,
 * and a front-end that omits the space after `;` must still parse.
 */
describe("cookieFlags", () => {
  it("reads Secure and HttpOnly from complete attribute names", () => {
    expect(cookieFlags("ibex_session=abc; Path=/; HttpOnly; Secure; SameSite=lax")).toEqual({
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      path: "/",
    })
  })

  it("does not treat SecureDisabled or HttpOnlyDisabled as the flags", () => {
    const flags = cookieFlags("ibex_session=abc; SecureDisabled; HttpOnlyDisabled")
    expect(flags.secure).toBe(false)
    expect(flags.httpOnly).toBe(false)
  })

  it("parses attributes with no space after the semicolon", () => {
    const flags = cookieFlags("ibex_session=abc;Path=/;HttpOnly;Secure;SameSite=Strict")
    expect(flags).toEqual({
      httpOnly: true,
      secure: true,
      sameSite: "strict",
      path: "/",
    })
  })
})

/**
 * Evidence is one file per state directory but one run id per launcher
 * invocation. A worker restart in the same run must keep the scenarios it
 * already recorded, while a new launcher that reuses the state directory must
 * drop the previous run's scenarios. The reuse case is the regression: the id
 * comes from `state.json`, never from the directory name.
 */
describe("evidence run scoping", () => {
  const dir = mkdtempSync(join(tmpdir(), "ibex-real-evidence-"))
  const file = join(dir, "evidence.json")
  const stateFile = join(dir, "state.json")
  const previousStateDir = process.env.IBEX_REAL_STATE_DIR
  const previousEvidenceFile = process.env.IBEX_REAL_EVIDENCE_FILE

  function publishRunId(runId: string): void {
    writeFileSync(stateFile, JSON.stringify({ runId }))
  }

  beforeEach(() => {
    process.env.IBEX_REAL_STATE_DIR = dir
    process.env.IBEX_REAL_EVIDENCE_FILE = file
  })

  afterEach(() => {
    rmSync(file, { force: true })
    rmSync(stateFile, { force: true })
    if (previousStateDir === undefined) delete process.env.IBEX_REAL_STATE_DIR
    else process.env.IBEX_REAL_STATE_DIR = previousStateDir
    if (previousEvidenceFile === undefined) delete process.env.IBEX_REAL_EVIDENCE_FILE
    else process.env.IBEX_REAL_EVIDENCE_FILE = previousEvidenceFile
  })

  it("drops an earlier run's scenario and keeps the current run's scenario", () => {
    // The same state-directory path, as when a caller reuses
    // `IBEX_REAL_STATE_DIR` or `--state-dir` between runs.
    publishRunId("run-one")
    writeFileSync(
      file,
      JSON.stringify({
        runId: "run-one",
        scenarios: {
          stale: { runId: "run-one", value: "must not survive" },
          kept: { runId: "run-two", value: "same run" },
        },
      }),
    )
    // A new launcher reusing the directory mints a new id and overwrites it.
    publishRunId("run-two")
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runId: string
      scenarios: Record<string, { runId: string; value: string }>
    }
    expect(data.runId).toBe("run-two")
    expect(data.scenarios.stale).toBeUndefined()
    expect(data.scenarios.kept.value).toBe("same run")
  })

  it("keeps a scenario when a worker restart rereads the same run id", () => {
    publishRunId("run-two")
    writeFileSync(
      file,
      JSON.stringify({
        runId: "run-two",
        scenarios: {
          earlier_worker: { runId: "run-two", value: "kept" },
        },
      }),
    )
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runId: string
      scenarios: Record<string, { runId: string; value: string }>
    }
    expect(data.runId).toBe("run-two")
    expect(data.scenarios.earlier_worker.value).toBe("kept")
  })

  it("does not carry a previous run's base fields into a new run", () => {
    // A new launcher reusing IBEX_REAL_EVIDENCE_FILE starts a new run. If no
    // scenario calls setEvidenceBase, the file must still not present the old
    // run's org ids or permission mask as this run's base.
    publishRunId("run-base-one")
    writeFileSync(
      file,
      JSON.stringify({
        runId: "run-base-one",
        orgIds: { alpha: "org-old" },
        permissions: 12345,
        scenarios: { stale: { runId: "run-base-one", value: "old" } },
      }),
    )
    publishRunId("run-base-two")
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runId: string
      orgIds?: unknown
      permissions?: unknown
      scenarios: Record<string, unknown>
    }
    expect(data.runId).toBe("run-base-two")
    expect(data.orgIds).toBeUndefined()
    expect(data.permissions).toBeUndefined()
    expect(data.scenarios.stale).toBeUndefined()
  })

  it("marks a run complete only when all six scenarios completed and no test failed", () => {
    publishRunId("run-complete")
    writeFileSync(
      file,
      JSON.stringify({
        runId: "run-complete",
        scenarios: Object.fromEntries(
          EXPECTED_SCENARIOS.map((name) => [name, { runId: "run-complete" }]),
        ),
      }),
    )
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runStatus: string
      completedScenarios: string[]
      missingScenarios: string[]
      failedTests: string[]
    }
    expect(data.runStatus).toBe("complete")
    expect(data.completedScenarios).toEqual([...EXPECTED_SCENARIOS].sort())
    expect(data.missingScenarios).toEqual([])
    expect(data.failedTests).toEqual([])
  })

  it("marks a run partial when a scenario is missing", () => {
    publishRunId("run-partial")
    writeFileSync(
      file,
      JSON.stringify({
        runId: "run-partial",
        scenarios: { s1_login: { runId: "run-partial" } },
      }),
    )
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runStatus: string
      completedScenarios: string[]
      missingScenarios: string[]
    }
    expect(data.runStatus).toBe("partial")
    expect(data.completedScenarios).toEqual(["s1_login"])
    expect(data.missingScenarios).toContain("s6_auth_unavailable")
  })

  it("marks a run partial when a same-run test failed after all scenarios completed", () => {
    publishRunId("run-failed")
    writeFileSync(
      file,
      JSON.stringify({
        runId: "run-failed",
        failedTests: ["S6 a frozen AuthService fails closed"],
        scenarios: Object.fromEntries(
          EXPECTED_SCENARIOS.map((name) => [name, { runId: "run-failed" }]),
        ),
      }),
    )
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runStatus: string
      failedTests: string[]
    }
    expect(data.runStatus).toBe("partial")
    expect(data.failedTests).toEqual(["S6 a frozen AuthService fails closed"])
  })

  it("marks a run aborted when no scenario completed", () => {
    publishRunId("run-aborted")
    writeEvidence()
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      runStatus: string
      completedScenarios: string[]
      missingScenarios: string[]
    }
    expect(data.runStatus).toBe("aborted")
    expect(data.completedScenarios).toEqual([])
    expect(data.missingScenarios).toEqual([...EXPECTED_SCENARIOS])
  })

  it("writes a scenario immediately with the launcher's run id", () => {
    publishRunId("run-immediate")
    recordScenario("immediate_evidence", { observed: true })
    const data = JSON.parse(readFileSync(file, "utf8")) as {
      scenarios: Record<string, { runId: string; observed: boolean }>
    }
    expect(data.scenarios.immediate_evidence).toEqual({
      runId: "run-immediate",
      observed: true,
    })
  })
})

/**
 * The dirty-tree digest must name the source that actually ran. The module
 * executes git from its own directory, so the regression is a scan that lists
 * only `services/console/e2e` while joining paths onto the repository root: an
 * untracked file in `e2e` throws ENOENT and an untracked file elsewhere is
 * silently omitted. Each case below builds a throwaway repository and asks from
 * the `e2e` directory, exactly as the Playwright spec does.
 */
describe("sourceIdentity source digest", () => {
  const repos: string[] = []

  function git(cwd: string, ...args: string[]): string {
    return execFileSync("git", ["-C", cwd, ...args], { encoding: "utf8" }).trim()
  }

  function createRepo(): string {
    const dir = mkdtempSync(join(tmpdir(), "ibex-source-identity-"))
    repos.push(dir)
    git(dir, "init", "-q")
    git(dir, "config", "user.email", "source-identity@example.invalid")
    git(dir, "config", "user.name", "IBEX source identity test")
    mkdirSync(join(dir, "services/console/e2e"), { recursive: true })
    writeFileSync(join(dir, "tracked.txt"), "committed\n")
    git(dir, "add", "-A")
    git(dir, "commit", "-qm", "initial")
    return dir
  }

  /** What the Playwright spec calls: the module's own directory, in this repo. */
  function moduleDir(repo: string): string {
    return join(repo, "services/console/e2e")
  }

  function digestOf(identity: SourceIdentity): string {
    if (identity.sourceDigest === undefined) {
      throw new Error("expected a dirty tree to carry a source digest")
    }
    return identity.sourceDigest.value
  }

  afterEach(() => {
    for (const dir of repos.splice(0)) rmSync(dir, { recursive: true, force: true })
  })

  it("records the exact commit and no digest on a clean tree", () => {
    const repo = createRepo()
    const identity = sourceIdentity({ cwd: moduleDir(repo) })
    expect(identity.worktree).toBe("clean")
    expect(identity.commit).toBe(git(repo, "rev-parse", "HEAD"))
    expect(identity.sourceDigest).toBeUndefined()
  })

  it("changes the digest when a tracked file changes", () => {
    const repo = createRepo()
    const cwd = moduleDir(repo)
    writeFileSync(join(repo, "tracked.txt"), "first edit\n")
    const first = digestOf(sourceIdentity({ cwd }))
    writeFileSync(join(repo, "tracked.txt"), "second edit\n")
    const second = digestOf(sourceIdentity({ cwd }))
    expect(second).toMatch(/^[0-9a-f]{64}$/)
    expect(second).not.toBe(first)
  })

  it("includes an untracked file inside services/console/e2e without throwing", () => {
    const repo = createRepo()
    const cwd = moduleDir(repo)
    writeFileSync(join(repo, "tracked.txt"), "dirty baseline\n")
    const before = digestOf(sourceIdentity({ cwd }))
    writeFileSync(join(repo, "services/console/e2e/untracked.json"), "{}\n")
    const after = digestOf(sourceIdentity({ cwd }))
    expect(after).not.toBe(before)
  })

  it("includes an untracked file elsewhere in the repository", () => {
    const repo = createRepo()
    const cwd = moduleDir(repo)
    writeFileSync(join(repo, "tracked.txt"), "dirty baseline\n")
    const before = digestOf(sourceIdentity({ cwd }))
    writeFileSync(join(repo, "root-untracked.txt"), "outside the module directory\n")
    const after = digestOf(sourceIdentity({ cwd }))
    expect(after).not.toBe(before)
  })

  it("produces different digests for two different dirty states", () => {
    const repo = createRepo()
    const cwd = moduleDir(repo)
    writeFileSync(join(repo, "first-untracked.txt"), "one\n")
    const first = digestOf(sourceIdentity({ cwd }))
    writeFileSync(join(repo, "second-untracked.txt"), "two\n")
    const second = digestOf(sourceIdentity({ cwd }))
    expect(second).not.toBe(first)
  })

  it("hashes binary bytes without decoding them as text", () => {
    const repo = createRepo()
    const cwd = moduleDir(repo)
    writeFileSync(join(repo, "blob.bin"), Buffer.from([0x00, 0xff, 0xfe, 0x01]))
    const first = digestOf(sourceIdentity({ cwd }))
    writeFileSync(join(repo, "blob.bin"), Buffer.from([0x00, 0xff, 0xfe, 0x02]))
    const second = digestOf(sourceIdentity({ cwd }))
    expect(second).not.toBe(first)
  })

  it("throws instead of returning a partial digest when an untracked file cannot be read", () => {
    const repo = createRepo()
    const cwd = moduleDir(repo)
    // A dangling symlink is listed as untracked, but it has no bytes to hash.
    symlinkSync(join(repo, "does-not-exist"), join(repo, "dangling-link"))
    expect(() => sourceIdentity({ cwd })).toThrow()
  })
})
