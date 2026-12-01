import { accessKeyRotationLabel, type AccessKey, type AccessMember, type AccessSession } from "@/lib/access-preview"
import type { AccessReveal, AccessSurface } from "@/lib/access-content"
import type { AccessTab } from "@/lib/access-query"

/**
 * Presentation helpers for board 47.
 *
 * The filtering, the result label and the reveal map move out of the view so they
 * can be unit-tested. The view keeps only route state and markup.
 */

export type AccessFilters = {
  q: string
  keyState: string
  memberState: string
}

function matches(query: string, ...values: (string | null | undefined)[]): boolean {
  const needle = query.trim().toLowerCase()
  if (!needle) return true
  return values.some((value) => (value ?? "").toLowerCase().includes(needle))
}

export function filterKeys(keys: AccessKey[], filters: AccessFilters): AccessKey[] {
  return keys.filter(
    (key) =>
      (filters.keyState === "all" || key.state === filters.keyState) &&
      matches(filters.q, key.prefix, key.createdBy, key.scopes.join(" "), key.environment),
  )
}

export function filterMembers(members: AccessMember[], filters: AccessFilters): AccessMember[] {
  return members.filter(
    (member) =>
      (filters.memberState === "all" || member.status === filters.memberState) &&
      matches(filters.q, member.name, member.email, member.role, member.scope),
  )
}

export function filterSessions(sessions: AccessSession[], filters: AccessFilters): AccessSession[] {
  return sessions.filter((session) =>
    matches(filters.q, session.actor, session.device, session.origin, session.mfa, session.state),
  )
}

/** "1 member" / "2 members" — the phrase the board and the tests both use. */
export function accessResultLabel(tab: AccessTab, count: number): string {
  const noun = tab === "keys" ? "key" : tab === "members" ? "member" : tab === "sessions" ? "session" : "role"
  return `${count} ${count === 1 ? noun : `${noun}s`}`
}

export function accessRevealFor(surface: AccessSurface, role: string): AccessReveal {
  return surface.reveal[role] ?? "metadata only"
}

export function memberStateTone(status: AccessMember["status"]): "ok" | "warn" {
  return status === "invited" ? "warn" : "ok"
}

export function keyStateTone(state: AccessKey["state"]): "ok" | "warn" | "neutral" {
  if (state === "overdue") return "warn"
  if (state === "revoked") return "neutral"
  return "ok"
}

export function keyRotationLabel(key: AccessKey): string {
  return accessKeyRotationLabel(key)
}

export function sessionStateTone(session: AccessSession): "ok" | "warn" {
  return session.mfa === "verified" ? "ok" : "warn"
}

/** Counts the page and the About disclosure both use. */
export function accessSummary(surface: AccessSurface) {
  return {
    keys: surface.keys.length,
    members: surface.members.length,
    sessions: surface.sessions.length,
    roles: surface.roles.length,
    activeKeys: surface.keys.filter((key) => key.state === "active").length,
    overdueKeys: surface.keys.filter((key) => key.state === "overdue").length,
    revokedKeys: surface.keys.filter((key) => key.state === "revoked").length,
    pendingInvites: surface.members.filter((member) => member.status === "invited").length,
    pendingMfa: surface.sessions.filter((session) => session.mfa === "pending").length,
  }
}

export function tabCounts(surface: AccessSurface): Record<AccessTab, number> {
  return {
    keys: surface.keys.length,
    members: surface.members.length,
    sessions: surface.sessions.length,
    roles: surface.roles.length,
  }
}
