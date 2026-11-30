import {
  formatGovernNumber,
  formatGovernPercent,
  formatGovernRelative,
  formatGovernShortDate,
  formatGovernStamp,
  shortDigest,
} from "@/lib/govern-format"
import type { DirectiveRow } from "@/lib/directive-view"
import type { DirectiveUsageRange } from "~~/shared/operator/contracts"
import type {
  PublicOperatorDirectiveDetail,
  PublicOperatorDirectiveSummary,
  PublicOperatorDirectivePage,
} from "~~/shared/operator/public"

/**
 * Presentation helpers for the directive detail (board 32).
 *
 * The contract is metadata-only, so nothing here may imply that an instruction
 * body was read: `content_digest` is an identity prefix, `content_bytes` is a
 * size, and a version is "live" only because the pointer names it. The diff,
 * the composition breakdown and the per-version metric compare are not served
 * at all and stay out of this module — the page marks them not exposed.
 */

export const DIRECTIVE_TABS = [
  { id: "versions", label: "Versions" },
  { id: "usage", label: "Usage" },
  { id: "diff", label: "Diff" },
  { id: "promotion", label: "Promotion" },
  { id: "audit", label: "Audit" },
] as const

export type DirectiveTabId = (typeof DIRECTIVE_TABS)[number]["id"]

export function isDirectiveTab(value: string): value is DirectiveTabId {
  return DIRECTIVE_TABS.some((tab) => tab.id === value)
}

export function directiveTabFromQuery(query: Record<string, unknown>): DirectiveTabId {
  const raw = typeof query.tab === "string" ? query.tab : ""
  return isDirectiveTab(raw) ? raw : "versions"
}

/** The `h1`: the agent's name and what the page is, or the bare noun while unread. */
export function directiveTitle(detail: PublicOperatorDirectiveDetail | null): string {
  return detail ? `${detail.agent_name} · directive` : "Directive"
}

export type DirectiveVersionState = "live" | "previous" | "retired"

export const DIRECTIVE_VERSION_STATE_LABELS: Record<DirectiveVersionState, string> = {
  live: "Live pointer",
  previous: "Previous",
  retired: "Retired",
}

export type DirectiveVersionRow = {
  key: string
  versionNum: number
  versionLabel: string
  state: DirectiveVersionState
  stateLabel: string
  publishedLabel: string
  publishedTitle: string
  digest: string
  sizeLabel: string
  isLive: boolean
}

/** The highest version number the read returned, or null for an empty timeline. */
export function latestVersionNum(detail: PublicOperatorDirectiveDetail): number | null {
  if (detail.versions.length === 0) return null
  return detail.versions.reduce((peak, version) => Math.max(peak, version.version_num), 0)
}

/**
 * The version immediately before the live one, by number.
 *
 * A rollback can leave the live pointer on an older version with a newer
 * version above it, so "previous" is the next number below the pointer — not
 * the second row in a newest-first list.
 */
export function previousVersionNum(detail: PublicOperatorDirectiveDetail): number | null {
  const live = detail.active_version_num
  if (live === null) return null
  return versionNumbers(detail)
    .filter((version) => version < live)
    .reduce<number | null>((best, version) => (best === null || version > best ? version : best), null)
}

function versionNumbers(detail: PublicOperatorDirectiveDetail): number[] {
  return detail.versions.map((version) => version.version_num)
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const kib = bytes / 1024
  if (kib < 1024) return `${kib.toFixed(kib < 10 ? 1 : 0)} KiB`
  return `${(kib / 1024).toFixed(1)} MiB`
}

/**
 * The version timeline, newest first as the API returns it.
 *
 * `state` is derived from the pointer, never from position: a version above the
 * pointer is retired, not live. "Previous" is the one number below the pointer
 * that the board labels as the predecessor.
 */
export function versionHistoryRows(detail: PublicOperatorDirectiveDetail): DirectiveVersionRow[] {
  const previous = previousVersionNum(detail)
  return detail.versions.map((version) => {
    const state: DirectiveVersionState =
      version.version_num === detail.active_version_num ? "live" : version.version_num === previous ? "previous" : "retired"
    return {
      key: `v${version.version_num}`,
      versionNum: version.version_num,
      versionLabel: `v${version.version_num}`,
      state,
      stateLabel: DIRECTIVE_VERSION_STATE_LABELS[state],
      publishedLabel: formatGovernShortDate(version.created_at),
      publishedTitle: formatGovernStamp(version.created_at),
      digest: shortDigest(version.content_digest),
      sizeLabel: formatBytes(version.content_bytes),
      isLive: version.version_num === detail.active_version_num,
    }
  })
}

export type DirectiveUsageRow = {
  key: string
  versionNum: number
  versionLabel: string
  sessions: number
  sessionsLabel: string
  lastSessionLabel: string
  lastSessionTitle: string
  isCurrent: boolean
  /** Share of the exact window total, or null when the total is zero. */
  shareLabel: string
  sharePercent: number
}

/** Per-version usage in the requested window, newest version first. */
export function usageRows(detail: PublicOperatorDirectiveDetail): DirectiveUsageRow[] {
  const total = detail.usage_total_sessions
  return [...detail.usage]
    .sort((left, right) => right.version_num - left.version_num)
    .map((row) => {
      const share = total > 0 ? (row.sessions / total) * 100 : null
      return {
        key: `v${row.version_num}`,
        versionNum: row.version_num,
        versionLabel: `v${row.version_num}`,
        sessions: row.sessions,
        sessionsLabel: formatGovernNumber(row.sessions),
        lastSessionLabel: row.last_session_at
          ? formatGovernRelative(row.last_session_at, detail.observed_at)
          : "Not recorded",
        lastSessionTitle: row.last_session_at ? formatGovernStamp(row.last_session_at) : "No session recorded",
        isCurrent: row.version_num === detail.active_version_num,
        shareLabel: share === null ? "No sessions in range" : formatGovernPercent(share),
        sharePercent: share ?? 0,
      }
    })
}

export type DirectiveUsageKpi = { label: string; value: string; helper: string }

export function usageKpis(detail: PublicOperatorDirectiveDetail): DirectiveUsageKpi[] {
  const busiest = [...detail.usage].sort((left, right) => right.sessions - left.sessions)[0] ?? null
  const offPointer = detail.usage
    .filter((row) => row.version_num !== detail.active_version_num)
    .reduce((sum, row) => sum + row.sessions, 0)
  return [
    {
      label: "Sessions in range",
      value: formatGovernNumber(detail.usage_total_sessions),
      helper: "exact window total",
    },
    {
      label: "Busiest version",
      value: busiest ? `v${busiest.version_num}` : "None",
      helper: busiest ? `${formatGovernNumber(busiest.sessions)} sessions` : "No usage in range",
    },
    {
      label: "Off the live pointer",
      value: formatGovernNumber(offPointer),
      helper: "ran before the pointer moved",
    },
    {
      label: "Window starts",
      value: formatGovernRelative(detail.usage_window_start, detail.observed_at),
      helper: formatGovernStamp(detail.usage_window_start),
    },
  ]
}

export type DirectiveAgentRow = { key: string; id: string; name: string; slug: string; sessionsLabel: string }

/**
 * "Agents using this directive".
 *
 * `operator.directives.get.v1` binds a directive to exactly one agent, so this
 * is the served answer rather than a joined list: one row, with the sessions
 * the usage window attributes to it.
 */
export function affectedAgents(detail: PublicOperatorDirectiveDetail): DirectiveAgentRow[] {
  return [
    {
      key: detail.agent_id,
      id: detail.agent_id,
      name: detail.agent_name,
      slug: detail.agent_slug,
      sessionsLabel: `${formatGovernNumber(detail.usage_total_sessions)} sessions`,
    },
  ]
}

export type DirectiveStateBadge = { label: string; tone: "ok" | "warn" | "neutral" }

export function directiveStateBadge(detail: PublicOperatorDirectiveDetail): DirectiveStateBadge {
  if (!detail.is_active) return { label: "Inactive", tone: "neutral" }
  if (detail.active_version_num === null) return { label: "No version published", tone: "warn" }
  return { label: `v${detail.active_version_num} live`, tone: "ok" }
}

/**
 * Effective since: when the live version was published.
 *
 * Read from the live version's own `created_at`, not from `updated_at`: a
 * rollback moves `updated_at` forward while the version that is in force is the
 * older one.
 */
export function effectiveSince(detail: PublicOperatorDirectiveDetail): string | null {
  const live = detail.versions.find((version) => version.version_num === detail.active_version_num)
  return live?.created_at ?? detail.last_version_at
}

export function directiveVerdict(detail: PublicOperatorDirectiveDetail | null): string {
  if (!detail) return "Directive unavailable"
  if (!detail.is_active) return "This directive is inactive: a new session resolves to no version"
  if (detail.active_version_num === null) {
    return detail.active_version_missing
      ? "The live pointer names a version this read cannot see"
      : "No version has been published for this directive"
  }
  return `New sessions resolve to v${detail.active_version_num}`
}

export const DETAIL_RANGE_LABELS: Record<DirectiveUsageRange, string> = {
  "24h": "Last 24 h",
  "7d": "Last 7 d",
  "30d": "Last 30 d",
}

/**
 * The neighbours of this directive in the index order the read guarantees
 * (updated_at descending, then id).
 *
 * The detail page loads the first index page to resolve them; a directive past
 * that page has no neighbour it can prove, and the header says so instead of
 * guessing.
 */
export function neighbourIds(
  page: PublicOperatorDirectivePage | null,
  directiveId: string,
): { previous: PublicOperatorDirectiveSummary | null; next: PublicOperatorDirectiveSummary | null; inPage: boolean } {
  if (!page) return { previous: null, next: null, inPage: false }
  const index = page.data.findIndex((entry) => entry.id === directiveId)
  if (index === -1) return { previous: null, next: null, inPage: false }
  return {
    previous: index > 0 ? page.data[index - 1]! : null,
    next: index < page.data.length - 1 ? page.data[index + 1]! : null,
    inPage: true,
  }
}

/** "v13 → v14" when both sides exist; null when there is nothing to compare. */
export function diffPair(detail: PublicOperatorDirectiveDetail): { from: number; to: number } | null {
  const to = detail.active_version_num
  if (to === null) return null
  const from = previousVersionNum(detail)
  return from === null ? null : { from, to }
}

/** The agent row a list row would link to, for the "up" link in the header. */
export function agentHref(row: Pick<DirectiveRow, "agentId">, returnTo: string): string {
  return `/agents/${encodeURIComponent(row.agentId)}?return=${encodeURIComponent(returnTo)}`
}
