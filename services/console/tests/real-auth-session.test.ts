import { describe, expect, it } from "vitest"

import { cookieFlags } from "../e2e/real-auth-session"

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
