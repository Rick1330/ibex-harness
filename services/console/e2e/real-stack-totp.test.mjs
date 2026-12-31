import test from "node:test"
import assert from "node:assert/strict"
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

import {
  base32Decode,
  currentTotpCode,
  freshLiveTotpCode,
  nextTotpStepDelayMs,
  parseOtpAuthUri,
  refusedTotpCode,
  totpCode,
} from "./totp.mjs"
import { enrollTotpForTenant, enrollTotpForTenants, totpUriPath } from "./real-stack-totp.mjs"

// RFC 6238 appendix B uses the ASCII secret "12345678901234567890". Its base32
// encoding is the standard 32-character string below.
const RFC_TEST_KEY = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"

test("base32Decode decodes the RFC 6238 test secret", () => {
  assert.equal(base32Decode(RFC_TEST_KEY).toString("utf8"), "12345678901234567890")
  assert.equal(base32Decode(`${RFC_TEST_KEY}====`).toString("utf8"), "12345678901234567890")
})

test("base32Decode accepts lowercase and embedded spaces", () => {
  assert.equal(
    base32Decode("gezd gnbv gy3t qojq gezd gnbv gy3t qojq").toString("utf8"),
    "12345678901234567890",
  )
})

test("base32Decode rejects an empty, malformed, or misplaced-padding secret", () => {
  assert.throws(() => base32Decode(""), /empty/)
  assert.throws(() => base32Decode(" \t\n"), /empty/)
  assert.throws(() => base32Decode("========"), /empty/)
  assert.throws(() => base32Decode("GEZD=GNBV"), /misplaced padding/)
  assert.throws(() => base32Decode("GEZDGNBV1"), /invalid character/)
  assert.throws(() => base32Decode("GEZDGNBV8"), /invalid character/)
  assert.throws(() => base32Decode("GEZDGNBV7"), /non-zero trailing bits/)
  assert.throws(() => base32Decode("A"), /non-zero trailing bits|decoded to no bytes/)
  assert.throws(() => base32Decode(42), /must be a string/)
})

test("totpCode matches RFC 6238 SHA1 vectors at 8 digits", () => {
  const vectors = [
    [59, "94287082"],
    [1111111109, "07081804"],
    [1111111111, "14050471"],
    [1234567890, "89005924"],
    [2000000000, "69279037"],
    [20000000000, "65353130"],
  ]
  for (const [seconds, expected] of vectors) {
    assert.equal(
      totpCode(RFC_TEST_KEY, { timestampMs: seconds * 1000, digits: 8 }),
      expected,
      `T=${seconds}`,
    )
  }
})

test("totpCode matches the 6-digit truncation of the RFC vectors", () => {
  const vectors = [
    [59, "287082"],
    [1111111109, "081804"],
    [1111111111, "050471"],
    [1234567890, "005924"],
    [2000000000, "279037"],
    [20000000000, "353130"],
  ]
  for (const [seconds, expected] of vectors) {
    assert.equal(
      totpCode(RFC_TEST_KEY, { timestampMs: seconds * 1000 }),
      expected,
      `T=${seconds}`,
    )
  }
})

test("nextTotpStepDelayMs returns the time to the next step plus the buffer", () => {
  // 1s before a 30s boundary, plus the default 1.5s buffer.
  assert.equal(nextTotpStepDelayMs(29_000), 2_500)
  // Exactly on a boundary: the next boundary is a full period away.
  assert.equal(nextTotpStepDelayMs(30_000), 31_500)
  // 1s after a boundary.
  assert.equal(nextTotpStepDelayMs(31_000), 30_500)
  // Buffer is configurable and never negative.
  assert.equal(nextTotpStepDelayMs(44_000, 30_000, 250), 16_250)
  assert.equal(nextTotpStepDelayMs(0, 30_000, 0), 30_000)
  assert.throws(() => nextTotpStepDelayMs(-1), /nowMs/)
  assert.throws(() => nextTotpStepDelayMs(0, 0), /periodMs/)
  assert.throws(() => nextTotpStepDelayMs(0, 30_000, -1), /skewBufferMs/)
})

test("freshLiveTotpCode returns the current code without sleeping when it is fresh", async () => {
  const nowMs = 1_700_000_000_000
  const current = currentTotpCode(RFC_TEST_KEY, nowMs)
  const lastAccepted = refusedTotpCode(RFC_TEST_KEY, { timestampMs: nowMs })
  assert.notEqual(lastAccepted, current)
  const sleeps = []
  const code = await freshLiveTotpCode(RFC_TEST_KEY, lastAccepted, {
    now: () => nowMs,
    sleep: async (ms) => {
      sleeps.push(ms)
    },
  })
  assert.equal(code, current)
  assert.deepEqual(sleeps, [])
})

test("freshLiveTotpCode waits for the next step and returns a different code", async () => {
  let nowMs = 1_700_000_000_000
  const lastAccepted = currentTotpCode(RFC_TEST_KEY, nowMs)
  const sleeps = []
  const code = await freshLiveTotpCode(RFC_TEST_KEY, lastAccepted, {
    now: () => nowMs,
    sleep: async (ms) => {
      sleeps.push(ms)
      nowMs += ms
    },
  })
  assert.equal(sleeps.length, 1)
  assert.equal(sleeps[0], nextTotpStepDelayMs(1_700_000_000_000))
  assert.notEqual(code, lastAccepted)
  assert.equal(code, currentTotpCode(RFC_TEST_KEY, 1_700_000_000_000 + sleeps[0]))
})

test("freshLiveTotpCode throws after bounded attempts when the clock is stuck without leaking", async () => {
  const nowMs = 1_700_000_000_000
  const lastAccepted = currentTotpCode(RFC_TEST_KEY, nowMs)
  const sleeps = []
  await assert.rejects(
    freshLiveTotpCode(RFC_TEST_KEY, lastAccepted, {
      now: () => nowMs,
      sleep: async (ms) => {
        sleeps.push(ms)
      },
    }),
    (error) => {
      assert.match(error.message, /fresh TOTP code/)
      assert.equal(error.message.includes(RFC_TEST_KEY), false)
      assert.equal(error.message.includes(lastAccepted), false)
      return true
    },
  )
  assert.equal(sleeps.length, 2)
})

test("totpCode uses a 30-second step by default and honours an explicit period", () => {
  assert.equal(
    totpCode(RFC_TEST_KEY, { timestampMs: 29_999 }),
    totpCode(RFC_TEST_KEY, { timestampMs: 0 }),
  )
  assert.notEqual(
    totpCode(RFC_TEST_KEY, { timestampMs: 29_999 }),
    totpCode(RFC_TEST_KEY, { timestampMs: 30_000 }),
  )
  assert.equal(
    totpCode(RFC_TEST_KEY, { timestampMs: 30_000, digits: 8, period: 60 }),
    totpCode(RFC_TEST_KEY, { timestampMs: 0, digits: 8, period: 60 }),
  )
})

test("refusedTotpCode is well-formed and outside the current and adjacent steps", () => {
  const now = 1_700_000_000_000
  const code = refusedTotpCode(RFC_TEST_KEY, { timestampMs: now })
  assert.match(code, /^[0-9]{6}$/)
  const valid = new Set(
    [-1, 0, 1].map((step) =>
      totpCode(RFC_TEST_KEY, { timestampMs: now + step * 30_000 }),
    ),
  )
  assert.equal(valid.has(code), false)
  // The fallback path also picks a value outside the valid window.
  const fallback = refusedTotpCode(RFC_TEST_KEY, { timestampMs: now, digits: 8 })
  assert.match(fallback, /^[0-9]{8}$/)
  const valid8 = new Set(
    [-1, 0, 1].map((step) =>
      totpCode(RFC_TEST_KEY, { timestampMs: now + step * 30_000, digits: 8 }),
    ),
  )
  assert.equal(valid8.has(fallback), false)
})

test("totpCode rejects invalid options and secrets", () => {
  assert.throws(() => totpCode(RFC_TEST_KEY, { digits: 5 }), /digits/)
  assert.throws(() => totpCode(RFC_TEST_KEY, { digits: 9 }), /digits/)
  assert.throws(() => totpCode(RFC_TEST_KEY, { period: 0 }), /period/)
  assert.throws(() => totpCode(RFC_TEST_KEY, { period: 1.5 }), /period/)
  assert.throws(() => totpCode(RFC_TEST_KEY, { timestampMs: -1 }), /timestamp/)
  assert.throws(() => totpCode(RFC_TEST_KEY, { timestampMs: Number.NaN }), /timestamp/)
  assert.throws(() => totpCode("NOT-A-SECRET"), /invalid character/)
})

test("parseOtpAuthUri extracts the secret and issuer parameters", () => {
  const uri =
    `otpauth://totp/IBEX:alpha%40example.com?algorithm=SHA1&digits=6&issuer=IBEX` +
    `&period=30&secret=${RFC_TEST_KEY}`
  const parsed = parseOtpAuthUri(uri)
  assert.equal(parsed.secret, RFC_TEST_KEY)
  assert.equal(parsed.digits, 6)
  assert.equal(parsed.period, 30)
  assert.equal(parsed.issuer, "IBEX")
  assert.equal(parsed.label, "IBEX:alpha@example.com")
})

test("parseOtpAuthUri defaults digits and period when omitted", () => {
  const parsed = parseOtpAuthUri(`otpauth://totp/IBEX:user?secret=${RFC_TEST_KEY}`)
  assert.equal(parsed.digits, 6)
  assert.equal(parsed.period, 30)
  assert.equal(parsed.issuer, null)
})

test("parseOtpAuthUri rejects a missing, non-totp, or malformed URI without echoing it", () => {
  const secretUri = `otpauth://totp/IBEX:user?secret=${RFC_TEST_KEY}&issuer=IBEX`
  assert.throws(() => parseOtpAuthUri(""), /required/)
  assert.throws(() => parseOtpAuthUri("https://example.com/totp"), /otpauth scheme/)
  assert.throws(() => parseOtpAuthUri("otpauth://hotp/IBEX:user?secret=ABC"), /totp type/)
  assert.throws(() => parseOtpAuthUri("otpauth://totp/IBEX:user"), /missing its secret/)
  assert.throws(() => parseOtpAuthUri(`otpauth://totp/?secret=${RFC_TEST_KEY}`), /missing its label/)
  assert.throws(() => parseOtpAuthUri("otpauth://totp/IBEX:user?secret=***"), /invalid character/)
  assert.throws(
    () => parseOtpAuthUri(`${secretUri}&algorithm=SHA256`),
    (error) => /unsupported algorithm/.test(error.message) && !error.message.includes(RFC_TEST_KEY),
  )
  assert.throws(
    () => parseOtpAuthUri(`${secretUri}&digits=9`),
    (error) => /invalid digits/.test(error.message) && !error.message.includes(RFC_TEST_KEY),
  )
  assert.throws(
    () => parseOtpAuthUri(`${secretUri}&period=0`),
    (error) => /invalid period/.test(error.message) && !error.message.includes(RFC_TEST_KEY),
  )
  assert.throws(
    () => parseOtpAuthUri(`not a url ${RFC_TEST_KEY}`),
    (error) => /not a valid URL/.test(error.message) && !error.message.includes(RFC_TEST_KEY),
  )
})

const ENROLLMENT_URI = `otpauth://totp/IBEX:owner?algorithm=SHA1&digits=6&issuer=IBEX&period=30&secret=${RFC_TEST_KEY}`

function enrollmentFixture() {
  const stateDir = mkdtempSync(join(tmpdir(), "ibex-totp-enroll-"))
  const tenant = {
    key: "alpha",
    patFile: join(stateDir, "alpha.pat"),
    orgId: "11111111-1111-4111-8111-111111111111",
    userId: "22222222-2222-4222-8222-222222222222",
  }
  writeFileSync(tenant.patFile, "ibex_pat_unit_only_secret\n", { mode: 0o600 })
  chmodSync(tenant.patFile, 0o600)
  const calls = []
  const fail = (message) => {
    throw new Error(message)
  }
  return {
    stateDir,
    tenant,
    calls,
    fail,
    log: () => {},
    repoRoot: "/repo",
    authGrpcAddr: "127.0.0.1:9091",
    caFile: join(stateDir, "server.crt"),
  }
}

test("enrollTotpForTenant runs begin and confirm without a secret in argv and keeps only the URI", () => {
  const fixture = enrollmentFixture()
  const uriFile = totpUriPath(fixture.stateDir, fixture.tenant.key)
  const run = (command, args, options) => {
    const subcommand = args[args.indexOf("./services/auth/cmd/totp-enroll") + 1]
    fixture.calls.push({ command, args, options, subcommand })
    if (subcommand === "begin") {
      writeFileSync(args[args.indexOf("-out") + 1], `${ENROLLMENT_URI}\n`, { mode: 0o600 })
    }
    if (subcommand === "confirm") {
      const codeFile = args[args.indexOf("-code-file") + 1]
      const code = readFileSync(codeFile, "utf8").trim()
      const now = Date.now()
      const accepted = new Set(
        [-1, 0, 1].map((step) => totpCode(RFC_TEST_KEY, { timestampMs: now + step * 30_000 })),
      )
      assert.equal(accepted.has(code), true)
      assert.match(code, /^[0-9]{6}$/)
      assert.equal(statSync(codeFile).mode & 0o777, 0o600)
    }
    return ""
  }
  try {
    const enrolled = enrollTotpForTenant({
      run,
      fail: fixture.fail,
      log: fixture.log,
      repoRoot: fixture.repoRoot,
      stateDir: fixture.stateDir,
      authGrpcAddr: fixture.authGrpcAddr,
      caFile: fixture.caFile,
      tenant: fixture.tenant,
    })
    assert.equal(enrolled.totpEnrolled, true)
    assert.equal(enrolled.totpUriFile, uriFile)
    assert.equal(existsSync(uriFile), true)
    assert.equal(statSync(uriFile).mode & 0o777, 0o600)
    assert.equal(existsSync(join(fixture.stateDir, "alpha.totp.code")), false)
    assert.equal(fixture.calls.length, 2)
    for (const call of fixture.calls) {
      assert.equal(call.command, "go")
      assert.equal(call.args.includes(fixture.tenant.patFile), true)
      assert.equal(call.args.some((arg) => arg.includes("ibex_pat_")), false)
      assert.equal(call.args.some((arg) => arg.includes("secret=")), false)
      assert.equal(call.args.some((arg) => arg.includes(ENROLLMENT_URI)), false)
      assert.equal(call.options.timeout > 0, true)
    }
    const beginArgs = fixture.calls[0].args
    assert.equal(beginArgs.includes("-ca-file"), true)
    assert.equal(beginArgs.includes(fixture.caFile), true)
    assert.equal(beginArgs.includes("-org-id"), true)
    assert.equal(beginArgs.includes(fixture.tenant.orgId), true)
    assert.equal(beginArgs.includes("-user-id"), true)
    assert.equal(beginArgs.includes(fixture.tenant.userId), true)
    const confirmArgs = fixture.calls[1].args
    assert.equal(confirmArgs.includes("-code-file"), true)
    assert.equal(confirmArgs.includes("-out"), false)
  } finally {
    rmSync(fixture.stateDir, { recursive: true, force: true })
  }
})

test("enrollTotpForTenant removes the URI and code files when confirm fails", () => {
  const fixture = enrollmentFixture()
  const run = (command, args) => {
    const subcommand = args[args.indexOf("./services/auth/cmd/totp-enroll") + 1]
    if (subcommand === "begin") {
      writeFileSync(args[args.indexOf("-out") + 1], `${ENROLLMENT_URI}\n`, { mode: 0o600 })
      return ""
    }
    throw new Error("confirm TOTP enrollment: rpc error")
  }
  try {
    assert.throws(
      () =>
        enrollTotpForTenant({
          run,
          fail: fixture.fail,
          log: fixture.log,
          repoRoot: fixture.repoRoot,
          stateDir: fixture.stateDir,
          authGrpcAddr: fixture.authGrpcAddr,
          caFile: fixture.caFile,
          tenant: fixture.tenant,
        }),
      /confirm TOTP enrollment/,
    )
    assert.equal(existsSync(totpUriPath(fixture.stateDir, "alpha")), false)
    assert.equal(existsSync(join(fixture.stateDir, "alpha.totp.code")), false)
  } finally {
    rmSync(fixture.stateDir, { recursive: true, force: true })
  }
})

test("enrollTotpForTenants enrolls every tenant in order", () => {
  const fixture = enrollmentFixture()
  const beta = {
    ...fixture.tenant,
    key: "beta",
    patFile: join(fixture.stateDir, "beta.pat"),
    orgId: "33333333-3333-4333-8333-333333333333",
    userId: "44444444-4444-4444-8444-444444444444",
  }
  writeFileSync(beta.patFile, "ibex_pat_unit_beta\n", { mode: 0o600 })
  const order = []
  const run = (_command, args) => {
    const subcommand = args[args.indexOf("./services/auth/cmd/totp-enroll") + 1]
    const uriFile = subcommand === "begin" ? args[args.indexOf("-out") + 1] : null
    if (uriFile) {
      writeFileSync(uriFile, `${ENROLLMENT_URI}\n`, { mode: 0o600 })
      order.push(uriFile)
    }
    return ""
  }
  try {
    const enrolled = enrollTotpForTenants({
      run,
      fail: fixture.fail,
      log: fixture.log,
      repoRoot: fixture.repoRoot,
      stateDir: fixture.stateDir,
      authGrpcAddr: fixture.authGrpcAddr,
      caFile: fixture.caFile,
      tenants: [fixture.tenant, beta],
    })
    assert.equal(enrolled.length, 2)
    assert.equal(enrolled.every((tenant) => tenant.totpEnrolled), true)
    assert.equal(order.length, 2)
    assert.equal(order[0].endsWith("alpha.totp.uri"), true)
    assert.equal(order[1].endsWith("beta.totp.uri"), true)
  } finally {
    rmSync(fixture.stateDir, { recursive: true, force: true })
  }
})
