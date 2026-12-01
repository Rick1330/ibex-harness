import { describe, expect, it } from "vitest"
import { ACCESS_FIXTURE, readLiveAccessSurface } from "../app/lib/access-content"
import {
  accessRevealFor,
  accessResultLabel,
  accessSummary,
  filterKeys,
  filterMembers,
  filterSessions,
  keyRotationLabel,
  keyStateTone,
  memberStateTone,
  sessionStateTone,
  tabCounts,
} from "../app/lib/access-detail"

describe("access filtering", () => {
  it("finds one member by name, which is what the frozen e2e asserts", () => {
    const members = filterMembers(ACCESS_FIXTURE.members, { q: "Avery", keyState: "all", memberState: "all" })
    expect(members).toHaveLength(1)
    expect(accessResultLabel("members", members.length)).toBe("1 member")
  })

  it("narrows keys by state and text", () => {
    const base = { q: "", keyState: "all", memberState: "all" }
    expect(filterKeys(ACCESS_FIXTURE.keys, base)).toHaveLength(6)
    expect(filterKeys(ACCESS_FIXTURE.keys, { ...base, keyState: "overdue" })).toHaveLength(1)
    expect(filterKeys(ACCESS_FIXTURE.keys, { ...base, keyState: "revoked" })).toHaveLength(1)
    expect(filterKeys(ACCESS_FIXTURE.keys, { ...base, q: "memory:write" })).toHaveLength(1)
  })

  it("keeps the key the drawer opens for", () => {
    const key = ACCESS_FIXTURE.keys.find((entry) => entry.id === "key_9f2a")
    expect(key).toBeDefined()
    expect(key?.prefix).toBe("ibx_live_…9f2a")
    expect(key?.scopes).not.toContain("secret")
  })

  it("filters sessions by device and MFA state", () => {
    const base = { q: "", keyState: "all", memberState: "all" }
    expect(filterSessions(ACCESS_FIXTURE.sessions, base)).toHaveLength(4)
    expect(filterSessions(ACCESS_FIXTURE.sessions, { ...base, q: "pending" })).toHaveLength(1)
    expect(filterSessions(ACCESS_FIXTURE.sessions, { ...base, q: "Chrome" })).toHaveLength(2)
  })

  it("filters members by invitation state", () => {
    const invited = filterMembers(ACCESS_FIXTURE.members, { q: "", keyState: "all", memberState: "invited" })
    expect(invited.map((member) => member.name)).toEqual(["Avery Brooks"])
  })
})

describe("access result labels", () => {
  it("pluralises per entity", () => {
    expect(accessResultLabel("keys", 6)).toBe("6 keys")
    expect(accessResultLabel("keys", 1)).toBe("1 key")
    expect(accessResultLabel("sessions", 4)).toBe("4 sessions")
    expect(accessResultLabel("roles", 4)).toBe("4 roles")
  })
})

describe("access reveal map", () => {
  it("gives content reveal a word per role, never a bare boolean", () => {
    expect(accessRevealFor(ACCESS_FIXTURE, "Owner")).toBe("allowed, audited")
    expect(accessRevealFor(ACCESS_FIXTURE, "Operator")).toBe("allowed, with reason")
    expect(accessRevealFor(ACCESS_FIXTURE, "Viewer")).toBe("metadata only")
  })

  it("falls back to metadata only for an unknown role rather than granting reveal", () => {
    expect(accessRevealFor(ACCESS_FIXTURE, "Contractor")).toBe("metadata only")
  })
})

describe("access tones and counts", () => {
  it("pairs every tone with a state word", () => {
    expect(memberStateTone("active")).toBe("ok")
    expect(memberStateTone("invited")).toBe("warn")
    expect(keyStateTone("active")).toBe("ok")
    expect(keyStateTone("overdue")).toBe("warn")
    expect(keyStateTone("revoked")).toBe("neutral")
    expect(sessionStateTone(ACCESS_FIXTURE.sessions[0]!)).toBe("ok")
    expect(sessionStateTone(ACCESS_FIXTURE.sessions[3]!)).toBe("warn")
  })

  it("counts what the page and the About disclosure both print", () => {
    const summary = accessSummary(ACCESS_FIXTURE)
    expect(summary).toMatchObject({
      keys: 6,
      members: 4,
      sessions: 4,
      roles: 4,
      overdueKeys: 1,
      revokedKeys: 1,
      pendingInvites: 1,
      pendingMfa: 1,
    })
    expect(tabCounts(ACCESS_FIXTURE)).toEqual({ keys: 6, members: 4, sessions: 4, roles: 4 })
  })

  it("labels a rotation window without a secret", () => {
    const active = ACCESS_FIXTURE.keys.find((key) => key.state === "active")!
    expect(keyRotationLabel(active)).toMatch(/^in \d+d$/)
    expect(keyRotationLabel(ACCESS_FIXTURE.keys.find((key) => key.state === "revoked")!)).toBe("revoked")
  })
})

describe("access live read", () => {
  it("fails closed because no route is served", async () => {
    await expect(readLiveAccessSurface()).rejects.toThrow(/design-only/)
  })
})
