import { expect, test, type Locator, type Page } from "@playwright/test"

import {
  agentActionPath,
  errorCode,
  forbidEvidenceValue,
  freshLiveTotpCode,
  liveTotpCode,
  mutationHeaders,
  mutationSourceIdentity,
  openAgentDetail,
  queryAgentAudit,
  readBffAgent,
  readBffAuditSummary,
  readMutationState,
  readTenantTotpSecret,
  recordMutationScenario,
  recordMutationTestOutcome,
  refusedCode,
  setMutationEvidenceBase,
  writeMutationEvidence,
  type MutationStackState,
  type MutationTenant,
} from "./real-agent-mutation"
import { API_URL, closeSession, loginTenant, type AuthSession } from "./real-auth-session"
import { BASE_URL, waitForHydration } from "./real-stack-journey"

/**
 * P0-05 — the two-organisation real-stack agent lifecycle mutation journey.
 *
 * `IBEX_REAL_PROFILE=nondev` boots staging AuthService with TOTP step-up
 * enabled and both owners enrolled through the internal `totp-enroll` CLI, the
 * Python API over TLS, a real Redis, and the Nuxt Console with its Nitro BFF.
 * This file proves: a wrong code is refused with no audit row; pause, activate,
 * and archive through the Console UI each carry a live TOTP code and append one
 * audit row; the ledger rows carry only identifiers and result metadata; and a
 * second organization's session gets 404 NOT_FOUND (not 403) when it tries to
 * mutate the first organization's agent.
 *
 * Secrets discipline: PATs, otpauth URIs/secrets, session cookies, TOTP codes,
 * and step-up proofs are never logged, asserted against, or written to the
 * evidence file. The evidence records statuses, codes, booleans, counts, and
 * action names only: no tenant, actor/user, or agent identifiers or secrets.
 * The launcher `runId` correlation UUID is the only UUID retained.
 */

const LIFECYCLE_PAYLOAD_KEYS = [
  "action",
  "agent_id",
  "idempotency_keyed",
  "status_after",
  "step_up_jti",
]

function stack(): MutationStackState {
  return readMutationState()
}

function tenants(): [MutationTenant, MutationTenant] {
  const [alpha, beta] = stack().tenants
  if (!alpha || !beta) throw new Error("the launcher provisioned fewer than two organisations")
  return [alpha, beta]
}

async function openActionDialog(page: Page, label: string, agentName: string): Promise<Locator> {
  await page.getByRole("button", { name: `${label} ${agentName}`, exact: true }).click()
  const dialog = page.getByRole("dialog", { name: `${label} ${agentName}`, exact: true })
  await expect(dialog).toBeVisible()
  return dialog
}

async function submitCodeAndWait(args: {
  page: Page
  dialog: Locator
  agentId: string
  action: string
  confirmLabel: string
  code: string
}) {
  const { page, dialog, agentId, action, confirmLabel, code } = args
  const responsePromise = page.waitForResponse((response) => {
    return (
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === agentActionPath(agentId, action)
    )
  })
  await dialog.getByLabel("6-digit authentication code").fill(code)
  await dialog.getByRole("button", { name: confirmLabel, exact: true }).click()
  const response = await responsePromise
  const text = await response.text()
  let json: unknown
  try {
    json = JSON.parse(text)
  } catch {
    json = undefined
  }
  return { status: response.status(), text, json }
}

async function signInTenant(browser: Parameters<typeof loginTenant>[0], tenant: MutationTenant) {
  return loginTenant(browser, tenant)
}

async function storageDump(page: Page): Promise<string> {
  return page.evaluate(() => {
    const dump = (store: Storage) =>
      Array.from({ length: store.length }, (_, index) => {
        const key = store.key(index)
        return key ? `${key}=${store.getItem(key)}` : ""
      }).join("\n")
    return `${dump(localStorage)}\n${dump(sessionStorage)}`
  })
}

test.beforeAll(() => {
  const source = mutationSourceIdentity()
  setMutationEvidenceBase({
    profile: "nondev",
    environment: "staging",
    ...(source.identity?.commit || source.commit
      ? { commit: source.identity?.commit ?? source.commit }
      : {}),
    ...(source.identity
      ? { sourceIdentity: source.identity }
      : { sourceIdentityUnavailable: true }),
    generatedAt: new Date().toISOString(),
    baseURL: BASE_URL,
    apiOrigin: API_URL,
  })
  writeMutationEvidence()
})

test.afterEach(() => {
  const info = test.info()
  if (info.error !== undefined || info.status !== info.expectedStatus) {
    recordMutationTestOutcome(info.title)
  }
})

test.afterAll(() => {
  writeMutationEvidence()
})

test("P0-05 two-org TOTP agent mutation journey with audit and cross-org refusal", async ({
  browser,
}) => {
  test.setTimeout(420_000)
  const state = stack()
  const [alpha, beta] = tenants()

  // --- S1: nondev profile with TOTP enabled and two enrolled owners ---------
  await test.step("S1 the nondev stack runs staging with TOTP enrollment published", () => {
    expect(state.profile, "profile").toBe("nondev")
    expect(state.environment, "environment").toBe("staging")
    expect(state.totpEnabled, "TOTP is enabled for the nondev stack").toBe(true)
    expect(state.tenants, "the launcher provisioned two organisations").toHaveLength(2)
    expect(alpha.totpEnrolled, "alpha owner enrolled").toBe(true)
    expect(beta.totpEnrolled, "beta owner enrolled").toBe(true)
    expect(Boolean(alpha.totpUriFile), "alpha URI file published").toBe(true)
    expect(Boolean(beta.totpUriFile), "beta URI file published").toBe(true)
    expect(alpha.orgId === beta.orgId, "organisations are distinct").toBe(false)
    recordMutationScenario("s1_nondev_totp_enabled", {
      profile: state.profile,
      environment: state.environment,
      totpEnabled: state.totpEnabled === true,
      tenantCount: state.tenants.length,
    })
  })

  // Read the enrolled secrets only in-process; the URI never reaches stdout.
  const alphaSecret = readTenantTotpSecret(alpha)
  const betaSecret = readTenantTotpSecret(beta)
  await test.step("S2 both owners hold distinct enrolled TOTP secrets", () => {
    expect(alphaSecret.length > 0, "alpha secret present").toBe(true)
    expect(betaSecret.length > 0, "beta secret present").toBe(true)
    expect(alphaSecret === betaSecret, "secrets are distinct").toBe(false)
    recordMutationScenario("s2_owners_enrolled", {
      alphaEnrolled: alpha.totpEnrolled === true,
      betaEnrolled: beta.totpEnrolled === true,
      distinctSecrets: alphaSecret !== betaSecret,
    })
  })

  const alphaSession: AuthSession = await signInTenant(browser, alpha)
  const submittedCodes: string[] = []
  let lastAlphaCode = ""
  const noteSubmittedCode = (code: string) => {
    submittedCodes.push(code)
    forbidEvidenceValue(code)
  }
  try {
    const page = alphaSession.page
    await openAgentDetail(page, alpha.agentId)
    await waitForHydration(page)
    await expect(
      page.getByRole("heading", { name: alpha.agentName, level: 1 }),
    ).toBeVisible()
    await expect(page.locator("[data-agent-status]")).toHaveText("Active")
    await expect(
      page.getByRole("button", { name: `Pause ${alpha.agentName}`, exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole("button", { name: `Archive ${alpha.agentName}`, exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole("button", { name: `Activate ${alpha.agentName}`, exact: true }),
    ).toHaveCount(0)

    // --- S3: one wrong code is refused; no status change and no audit row ---
    const auditBeforeWrong = await readBffAuditSummary(alphaSession)
    expect(auditBeforeWrong.continuity_ok, "audit chain continuous before wrong code").toBe(true)
    const wrongCode = refusedCode(alphaSecret)
    noteSubmittedCode(wrongCode)
    const pauseDialog = await openActionDialog(page, "Pause", alpha.agentName)
    const wrongResponse = await submitCodeAndWait({
      page,
      dialog: pauseDialog,
      agentId: alpha.agentId,
      action: "pause",
      confirmLabel: "Pause agent",
      code: wrongCode,
    })
    await expect(pauseDialog.getByRole("alert")).toContainText(
      "That authentication code was not accepted",
    )
    await expect(pauseDialog.getByLabel("6-digit authentication code")).toHaveValue("")
    await expect(page.locator("[data-agent-status]")).toHaveText("Active")
    await expect(pauseDialog).toBeVisible()
    // One wrong attempt only: the fixture must not lock the owner out.
    const auditAfterWrong = await readBffAuditSummary(alphaSession)
    const entriesUnchangedAfterWrong = auditAfterWrong.entries === auditBeforeWrong.entries
    await test.step("S3 the wrong TOTP code is refused with no mutation or audit row", () => {
      expect(wrongResponse.status, "wrong code BFF status").toBe(403)
      expect(errorCode(wrongResponse.json), "wrong code error code").toBe(
        "PERMISSION_ELEVATION_DENIED",
      )
      expect(wrongResponse.text.includes("eyJ"), "refusal carries no proof JWT").toBe(false)
      expect(entriesUnchangedAfterWrong, "wrong code appends no audit row").toBe(true)
      expect(auditAfterWrong.continuity_ok, "audit chain continuous after wrong code").toBe(true)
      recordMutationScenario("s3_wrong_code_refused", {
        wrongStatus: wrongResponse.status,
        wrongCode: errorCode(wrongResponse.json),
        alertShown: true,
        codeCleared: true,
        statusUnchanged: true,
        auditEntriesBefore: auditBeforeWrong.entries,
        auditEntriesAfter: auditAfterWrong.entries,
        auditEntriesUnchanged: entriesUnchangedAfterWrong,
        continuityOk: auditAfterWrong.continuity_ok,
      })
    })

    // --- S4: pause, activate, archive with live codes through the UI -------
    // The wrong-code dialog stayed open for a retry, so the valid pause code
    // is submitted in that same dialog instead of reopening it through a
    // now-inert modal backdrop.
    const pauseCode = await freshLiveTotpCode(alphaSecret, lastAlphaCode)
    noteSubmittedCode(pauseCode)
    const pauseResponse = await submitCodeAndWait({
      page,
      dialog: pauseDialog,
      agentId: alpha.agentId,
      action: "pause",
      confirmLabel: "Pause agent",
      code: pauseCode,
    })
    await expect(pauseDialog).toBeHidden()
    await expect(page.locator("[data-agent-status]")).toHaveText("Paused")
    await expect(page.getByText("Agent status updated to paused.", { exact: true })).toBeAttached()
    lastAlphaCode = pauseCode
    await expect(
      page.getByRole("button", { name: `Activate ${alpha.agentName}`, exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole("button", { name: `Pause ${alpha.agentName}`, exact: true }),
    ).toHaveCount(0)

    const activateDialog = await openActionDialog(page, "Activate", alpha.agentName)
    const activateCode = await freshLiveTotpCode(alphaSecret, lastAlphaCode)
    noteSubmittedCode(activateCode)
    const activateResponse = await submitCodeAndWait({
      page,
      dialog: activateDialog,
      agentId: alpha.agentId,
      action: "activate",
      confirmLabel: "Activate agent",
      code: activateCode,
    })
    await expect(page.locator("[data-agent-status]")).toHaveText("Active")
    await expect(page.getByText("Agent status updated to active.", { exact: true })).toBeAttached()
    lastAlphaCode = activateCode

    const archiveDialog = await openActionDialog(page, "Archive", alpha.agentName)
    await expect(archiveDialog).toContainText("status becomes archived")
    await expect(archiveDialog).toContainText("agent-bound tokens are revoked")
    await expect(archiveDialog).toContainText("does not restore revoked tokens")
    const archiveCode = await freshLiveTotpCode(alphaSecret, lastAlphaCode)
    noteSubmittedCode(archiveCode)
    const archiveResponse = await submitCodeAndWait({
      page,
      dialog: archiveDialog,
      agentId: alpha.agentId,
      action: "archive",
      confirmLabel: "Archive agent",
      code: archiveCode,
    })
    await expect(archiveDialog).toBeHidden()
    await expect(page.locator("[data-agent-status]")).toHaveText("Archived")
    await expect(page.getByText("Agent status updated to archived.", { exact: true })).toBeAttached()
    lastAlphaCode = archiveCode
    await expect(
      page.getByRole("button", { name: `Archive ${alpha.agentName}`, exact: true }),
    ).toHaveCount(0)

    for (const [label, result, expectedStatus] of [
      ["pause", pauseResponse, "paused"],
      ["activate", activateResponse, "active"],
      ["archive", archiveResponse, "archived"],
    ] as const) {
      expect(result.status, `${label} BFF status`).toBe(200)
      const status = (result.json as { status?: string } | undefined)?.status
      expect(status, `${label} response status`).toBe(expectedStatus)
      expect(result.text.includes("eyJ"), `${label} response leaked a proof`).toBe(false)
    }
    const responseTexts = [pauseResponse.text, activateResponse.text, archiveResponse.text]
    const codeInResponse = submittedCodes.some((code) =>
      responseTexts.some((text) => text.includes(code)),
    )
    expect(codeInResponse, "a mutation response leaked a submitted code").toBe(false)

    const auditAfter = await readBffAuditSummary(alphaSession)
    const entriesDelta = auditAfter.entries - auditAfterWrong.entries
    const auditRows = queryAgentAudit({
      orgId: alpha.orgId,
      agentId: alpha.agentId,
      foreignOrgId: beta.orgId,
    })
    const chronological = [...auditRows.rows].reverse()
    const expectedActions = [
      "operator.agent.pause",
      "operator.agent.activate",
      "operator.agent.archive",
    ]
    const expectedStatuses = ["paused", "active", "archived"]
    const bodyText = await page.innerText("body")
    const urlText = page.url()
    const storage = await storageDump(page)
    const codesInUrl = submittedCodes.some((code) => urlText.includes(code))
    const codesInDom = submittedCodes.some((code) => bodyText.includes(code))
    const codesInStorage = submittedCodes.some((code) => storage.includes(code))
    const proofInDom = bodyText.includes("eyJ") || urlText.includes("eyJ") || storage.includes("eyJ")

    await test.step("S4 pause, activate and archive apply with live TOTP codes", () => {
      expect(page.url()).toContain(`/agents/${alpha.agentId}`)
      expect(codesInUrl, "a submitted code reached the URL").toBe(false)
      expect(codesInDom, "a submitted code reached the DOM").toBe(false)
      expect(codesInStorage, "a submitted code reached browser storage").toBe(false)
      expect(proofInDom, "a step-up proof reached the browser").toBe(false)
    })

    await test.step("S4 the audit chain grew by three and the rows carry only metadata", () => {
      expect(entriesDelta, "one audit row per applied mutation").toBe(3)
      expect(auditAfter.continuity_ok, "audit chain continuous after mutations").toBe(true)
      expect(auditRows.read_only, "audit query was read-only").toBe(true)
      expect(auditRows.total_rows, "three audit rows for the agent").toBe(3)
      expect(chronological.length, "three rows returned").toBe(3)
      expect(chronological.map((row) => row.action)).toEqual(expectedActions)
      expect(chronological.map((row) => row.payload.action)).toEqual(expectedActions)
      expect(chronological.map((row) => row.payload.status_after)).toEqual(expectedStatuses)
      expect(chronological.map((row) => row.seq)).toEqual(
        [...chronological.map((row) => row.seq)].sort((left, right) => left - right),
      )
      for (const [index, row] of chronological.entries()) {
        expect(row.purpose, `row ${index} purpose`).toBe("operator_agent_lifecycle")
        expect(row.policy_result, `row ${index} policy result`).toBe("allow")
        expect(row.object_type, `row ${index} object type`).toBe("agent")
        expect(row.object_id, `row ${index} object id`).toBe(alpha.agentId)
        expect(row.request_id_present, `row ${index} request id present`).toBe(true)
        expect(row.payload.agent_id, `row ${index} payload agent id`).toBe(alpha.agentId)
        expect(row.payload.step_up_jti_present, `row ${index} step-up proof id present`).toBe(
          true,
        )
        expect(row.payload.idempotency_keyed, `row ${index} idempotency keyed`).toBe(true)
        expect([...row.payload_keys].sort(), `row ${index} payload keys`).toEqual(
          LIFECYCLE_PAYLOAD_KEYS,
        )
      }
      expect(auditRows.foreign_org_rows_referencing_agent, "no foreign org audit row").toBe(0)
      const serialized = JSON.stringify(auditRows)
      expect(serialized.includes("otpauth://"), "audit query output has no otpauth URI").toBe(false)
      expect(serialized.includes("secret="), "audit query output has no TOTP secret").toBe(false)
      expect(serialized.includes("ibex_pat_"), "audit query output has no PAT").toBe(false)
      expect(serialized.includes('"step_up_jti":'), "audit query output has no proof id value").toBe(
        false,
      )
      recordMutationScenario("s4_lifecycle_actions_audited", {
        statuses: {
          pause: pauseResponse.status,
          activate: activateResponse.status,
          archive: archiveResponse.status,
        },
        finalStatus: "archived",
        entriesBefore: auditAfterWrong.entries,
        entriesAfter: auditAfter.entries,
        entriesDelta,
        continuityOk: auditAfter.continuity_ok,
        rowCount: chronological.length,
        actions: chronological.map((row) => row.action),
        statusesAfter: chronological.map((row) => row.payload.status_after),
        purposeAllMatched: true,
        policyResultAllAllowed: true,
        objectTypeAllAgent: true,
        objectIdAllMatched: true,
        requestIdPresentAll: true,
        payloadKeysExactAll: true,
        stepUpJtiPresentAll: true,
        idempotencyKeyedAll: true,
        foreignRowsReferencingAgent: auditRows.foreign_org_rows_referencing_agent,
        codesInUrl,
        codesInDom,
        codesInStorage,
        proofInDom,
      })
    })

    // --- S5: the second organization cannot read or mutate alpha's agent ---
    const betaSession: AuthSession = await signInTenant(browser, beta)
    try {
      const betaAuditBefore = await readBffAuditSummary(betaSession)
      const betaCode = liveTotpCode(betaSecret)
      forbidEvidenceValue(betaCode)
      const foreignGet = await betaSession.context.request.get(
        `/api/operator/agents/${alpha.agentId}`,
      )
      const foreignGetText = await foreignGet.text()
      const foreignGetJson = (() => {
        try {
          return JSON.parse(foreignGetText) as unknown
        } catch {
          return undefined
        }
      })()

      const foreignPost = await betaSession.context.request.post(
        agentActionPath(alpha.agentId, "pause"),
        {
          headers: mutationHeaders(betaSession, `/agents/${beta.agentId}`),
          data: { code: betaCode },
          failOnStatusCode: false,
        },
      )
      const foreignGetStatus = foreignGet.status()
      const foreignPostStatus = foreignPost.status()
      const foreignPostText = await foreignPost.text()
      const foreignPostJson = (() => {
        try {
          return JSON.parse(foreignPostText) as unknown
        } catch {
          return undefined
        }
      })()

      const alphaDetailAfter = await readBffAgent(alphaSession, alpha.agentId)
      const auditAfterCross = await readBffAuditSummary(alphaSession)
      const betaAuditAfter = await readBffAuditSummary(betaSession)
      const auditRowsAfterCross = queryAgentAudit({
        orgId: alpha.orgId,
        agentId: alpha.agentId,
        foreignOrgId: beta.orgId,
      })
      const alphaIdentifiers = [
        alpha.orgId,
        alpha.name,
        alpha.slug,
        alpha.agentName,
        alpha.agentSlug,
        alpha.memoryId,
        alpha.sessionId,
        alpha.sessionExternalId,
      ]
      const getLeak = alphaIdentifiers.some((value) => foreignGetText.includes(value))
      const postLeak = alphaIdentifiers.some((value) => foreignPostText.includes(value))
      const alphaEntriesUnchanged = auditAfterCross.entries === auditAfter.entries
      const betaEntriesUnchanged = betaAuditAfter.entries === betaAuditBefore.entries

      await test.step("S5 beta's session gets 404 NOT_FOUND (not 403) for alpha's agent", () => {
        expect(foreignGetStatus, "foreign detail GET status").toBe(404)
        expect(errorCode(foreignGetJson), "foreign detail GET code").toBe("NOT_FOUND")
        expect(getLeak, "foreign detail refusal leaks alpha identifiers").toBe(false)
        expect(foreignPostStatus, "foreign mutation POST status").toBe(404)
        expect(foreignPostStatus, "foreign mutation is not a step-up refusal").not.toBe(403)
        expect(errorCode(foreignPostJson), "foreign mutation POST code").toBe("NOT_FOUND")
        expect(postLeak, "foreign mutation refusal leaks alpha identifiers").toBe(false)
      })

      await test.step("S5 alpha's agent stays archived and its audit ledger is unchanged", () => {
        expect(alphaDetailAfter.status, "alpha detail read after refusal").toBe(200)
        expect((alphaDetailAfter.json as { status?: string } | undefined)?.status).toBe("archived")
        expect(alphaEntriesUnchanged, "alpha audit entries unchanged by foreign attempt").toBe(true)
        expect(auditAfterCross.continuity_ok, "alpha audit chain still continuous").toBe(true)
        expect(betaEntriesUnchanged, "beta audit entries unchanged").toBe(true)
        expect(
          auditRowsAfterCross.foreign_org_rows_referencing_agent,
          "still no beta audit row referencing alpha's agent",
        ).toBe(0)
        expect(auditRowsAfterCross.total_rows, "alpha still has three agent audit rows").toBe(3)
      })

      recordMutationScenario("s5_cross_org_mutation_refused", {
        foreignGetStatus,
        foreignGetCode: errorCode(foreignGetJson),
        foreignGetLeak: getLeak,
        foreignMutationStatus: foreignPostStatus,
        foreignMutationCode: errorCode(foreignPostJson),
        foreignMutationLeak: postLeak,
        foreignMutationNotPermissionRefusal: foreignPostStatus !== 403,
        alphaAgentStillArchived:
          (alphaDetailAfter.json as { status?: string } | undefined)?.status === "archived",
        alphaAuditEntriesBefore: auditAfter.entries,
        alphaAuditEntriesAfter: auditAfterCross.entries,
        alphaAuditEntriesUnchanged: alphaEntriesUnchanged,
        betaAuditEntriesUnchanged: betaEntriesUnchanged,
        auditContinuityOk: auditAfterCross.continuity_ok,
        alphaAuditRowCount: auditRowsAfterCross.total_rows,
        foreignRowsReferencingAgent: auditRowsAfterCross.foreign_org_rows_referencing_agent,
      })
    } finally {
      await closeSession(betaSession)
    }
  } finally {
    await closeSession(alphaSession)
  }
})
