/**
 * RFC 6238 TOTP (HMAC-SHA1, 30-second step, 6 digits) for the real-stack
 * mutation journey.
 *
 * The launcher uses this to confirm enrollment through `totp-enroll`, and the
 * Playwright journey uses it to produce a live code per lifecycle action. The
 * secret is read only in-process and never logged, returned in an error, or
 * written into evidence. Errors are fixed strings so a malformed URI cannot
 * echo the secret it carried.
 */
import { createHmac } from "node:crypto"

const BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
const BASE32_LOOKUP = new Map([...BASE32_ALPHABET].map((char, index) => [char, index]))
const MIN_DIGITS = 6
const MAX_DIGITS = 8
const DEFAULT_PERIOD_SECONDS = 30

function base32Value(char) {
  const value = BASE32_LOOKUP.get(char)
  return value === undefined ? null : value
}

/**
 * Decode an RFC 4648 base32 secret. Padding is optional; whitespace and
 * lowercase are normalized. Invalid characters, impossible lengths, or
 * leftover non-zero bits throw a fixed message that never includes the input.
 *
 * @param {string} input
 * @returns {Buffer}
 */
export function base32Decode(input) {
  if (typeof input !== "string") throw new Error("base32 secret must be a string")
  const normalized = input.trim().toUpperCase().replace(/\s+/g, "")
  if (normalized === "") throw new Error("base32 secret is empty")
  const withoutPadding = normalized.replace(/=+$/u, "")
  if (withoutPadding.includes("=")) throw new Error("base32 secret has misplaced padding")
  if (withoutPadding.length === 0) throw new Error("base32 secret is empty")
  const bytes = []
  let buffer = 0
  let bits = 0
  for (const char of withoutPadding) {
    const value = base32Value(char)
    if (value === null) throw new Error("base32 secret contains an invalid character")
    buffer = (buffer << 5) | value
    bits += 5
    if (bits >= 8) {
      bits -= 8
      bytes.push((buffer >> bits) & 0xff)
      buffer &= (1 << bits) - 1
    }
  }
  // RFC 4648 requires the unused trailing bits to be zero.
  if (bits > 0 && buffer !== 0) throw new Error("base32 secret has non-zero trailing bits")
  if (bytes.length === 0) throw new Error("base32 secret decoded to no bytes")
  return Buffer.from(bytes)
}

function isValidDigits(digits) {
  return Number.isInteger(digits) && digits >= MIN_DIGITS && digits <= MAX_DIGITS
}

function isValidPeriod(period) {
  return Number.isInteger(period) && period > 0
}

/**
 * Compute the RFC 6238 TOTP code for an instant. The counter is the Unix time
 * in seconds divided by `period`; the dynamic truncation is the HOTP step of
 * RFC 4226.
 *
 * @param {string} secretBase32
 * @param {{ timestampMs?: number, digits?: number, period?: number }} [options]
 * @returns {string}
 */
export function totpCode(secretBase32, options = {}) {
  const digits = options.digits ?? MIN_DIGITS
  const period = options.period ?? DEFAULT_PERIOD_SECONDS
  const timestampMs = options.timestampMs ?? Date.now()
  if (!isValidDigits(digits)) throw new Error(`totp digits must be an integer ${MIN_DIGITS}-${MAX_DIGITS}`)
  if (!isValidPeriod(period)) throw new Error("totp period must be a positive integer")
  if (typeof timestampMs !== "number" || !Number.isFinite(timestampMs) || timestampMs < 0) {
    throw new Error("totp timestamp must be a non-negative finite number")
  }
  const key = base32Decode(secretBase32)
  const counter = Math.floor(timestampMs / 1000 / period)
  const message = Buffer.alloc(8)
  message.writeBigUInt64BE(BigInt(counter))
  const digest = createHmac("sha1", key).update(message).digest()
  const offset = digest[digest.length - 1] & 0x0f
  const binary =
    ((digest[offset] & 0x7f) << 24) |
    ((digest[offset + 1] & 0xff) << 16) |
    ((digest[offset + 2] & 0xff) << 8) |
    (digest[offset + 3] & 0xff)
  return String(binary % 10 ** digits).padStart(digits, "0")
}

/** The code for the current wall clock, for callers that want the label to say so. */
export function currentTotpCode(secretBase32, nowMs = Date.now()) {
  return totpCode(secretBase32, { timestampMs: nowMs })
}

/**
 * Milliseconds from `nowMs` until the next 30-second step boundary plus a
 * safety buffer, so a code computed after sleeping falls strictly in the next
 * step. At an exact boundary the next boundary is a full period away.
 *
 * @param {number} [nowMs]
 * @param {number} [periodMs]
 * @param {number} [skewBufferMs]
 * @returns {number}
 */
export function nextTotpStepDelayMs(
  nowMs = Date.now(),
  periodMs = 30_000,
  skewBufferMs = 1_500,
) {
  if (typeof nowMs !== "number" || !Number.isFinite(nowMs) || nowMs < 0) {
    throw new Error("nowMs must be a non-negative finite number")
  }
  if (!Number.isInteger(periodMs) || periodMs <= 0) {
    throw new Error("periodMs must be a positive integer")
  }
  if (typeof skewBufferMs !== "number" || !Number.isFinite(skewBufferMs) || skewBufferMs < 0) {
    throw new Error("skewBufferMs must be a non-negative finite number")
  }
  const remainingMs = periodMs - (nowMs % periodMs)
  return Math.max(0, remainingMs + skewBufferMs)
}

/**
 * Produce a TOTP code that differs from the last code the AuthService accepted.
 * AuthService consumes each successful step-up's 30-second step, so a second
 * mutation in the same step must wait for the next one. `now` and `sleep` are
 * injectable for tests. Never logs or echoes the secret or a computed code.
 *
 * @param {string} secretBase32
 * @param {string} lastAcceptedCode
 * @param {{ now?: () => number, sleep?: (ms: number) => Promise<void> }} [deps]
 * @returns {Promise<string>}
 */
export async function freshLiveTotpCode(secretBase32, lastAcceptedCode, deps = {}) {
  const now = deps.now ?? Date.now
  const sleep =
    deps.sleep ?? ((ms) => new Promise((resolve) => setTimeout(resolve, ms)))
  const maxAttempts = 3
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const code = currentTotpCode(secretBase32, now())
    if (code !== lastAcceptedCode) return code
    if (attempt === maxAttempts - 1) break
    await sleep(nextTotpStepDelayMs(now()))
  }
  throw new Error("could not obtain a fresh TOTP code for the next time step")
}

/**
 * A well-formed code that is NOT valid for the current step, the adjacent steps
 * `pquerna/otp` accepts (skew 1), or the two neighbouring steps beyond them.
 * The journey uses it for the one deliberate wrong-code attempt; excluding the
 * extra steps keeps it refused even if the clock crosses a 30-second boundary
 * between computing the code and submitting the dialog.
 *
 * @param {string} secretBase32
 * @param {{ timestampMs?: number, digits?: number, period?: number }} [options]
 * @returns {string}
 */
export function refusedTotpCode(secretBase32, options = {}) {
  const timestampMs = options.timestampMs ?? Date.now()
  const digits = options.digits ?? MIN_DIGITS
  const period = options.period ?? DEFAULT_PERIOD_SECONDS
  const valid = new Set(
    [-3, -2, -1, 0, 1, 2, 3].map((step) =>
      totpCode(secretBase32, {
        timestampMs: timestampMs + step * period * 1000,
        digits,
        period,
      }),
    ),
  )
  const candidates =
    digits === 6
      ? [
          "000000",
          "111111",
          "222222",
          "333333",
          "444444",
          "555555",
          "666666",
          "777777",
          "888888",
          "999999",
          "012345",
          "123456",
          "654321",
        ]
      : []
  for (const candidate of candidates) {
    if (!valid.has(candidate)) return candidate
  }
  for (let value = 0; value < 10 ** digits; value += 1) {
    const candidate = String(value).padStart(digits, "0")
    if (!valid.has(candidate)) return candidate
  }
  throw new Error("could not choose a refused totp code")
}

/**
 * Parse an `otpauth://totp/...` URI and validate its parameters. Returns the
 * base32 secret and the parameters the issuer declared. Never echoes the URI
 * or secret in an error.
 *
 * @param {string} uri
 * @returns {{ secret: string, digits: number, period: number, issuer: string | null, label: string }}
 */
export function parseOtpAuthUri(uri) {
  if (typeof uri !== "string" || uri.trim() === "") {
    throw new Error("otpauth URI is required")
  }
  let parsed
  try {
    parsed = new URL(uri.trim())
  } catch {
    // Drop the URI from the message: it carries the shared secret.
    throw new Error("otpauth URI is not a valid URL")
  }
  if (parsed.protocol !== "otpauth:") throw new Error("otpauth URI must use the otpauth scheme")
  if (parsed.hostname !== "totp") throw new Error("otpauth URI must name the totp type")
  const secret = parsed.searchParams.get("secret")
  if (secret === null || secret.trim() === "") throw new Error("otpauth URI is missing its secret")
  // Validate the secret now so a malformed one fails here, not mid-encryption.
  base32Decode(secret)
  const algorithm = parsed.searchParams.get("algorithm")
  if (algorithm !== null && algorithm.trim().toUpperCase() !== "SHA1") {
    throw new Error("otpauth URI uses an unsupported algorithm")
  }
  const rawDigits = parsed.searchParams.get("digits")
  const digits = rawDigits === null ? MIN_DIGITS : Number(rawDigits)
  if (!isValidDigits(digits)) throw new Error("otpauth URI declares invalid digits")
  const rawPeriod = parsed.searchParams.get("period")
  const period = rawPeriod === null ? DEFAULT_PERIOD_SECONDS : Number(rawPeriod)
  if (!isValidPeriod(period)) throw new Error("otpauth URI declares an invalid period")
  const label = decodeURIComponent(parsed.pathname.replace(/^\/+/u, ""))
  if (label === "") throw new Error("otpauth URI is missing its label")
  const issuer = parsed.searchParams.get("issuer")
  return { secret, digits, period, issuer: issuer?.trim() || null, label }
}
