import type { PublicPlatformHealth } from "~~/shared/operator/public"
import {
  PLATFORM_STALE_AFTER_SECONDS,
  platformDependencyCounts,
  platformDependencyEntries,
  platformDependencyName,
  platformDependencyStatusLabel,
  sortPlatformDependencies,
  type PlatformDependencyStatus,
  type PlatformReadinessState,
} from "@/lib/platform-readiness"
import { formatSeconds } from "@/lib/format"
import {
  formatGovernClock,
  formatGovernNumber,
  formatGovernShortDate,
  formatGovernStamp,
  shortDigest,
} from "@/lib/govern-format"
import { liveStaleness, type LiveStaleness } from "@/lib/live-format"

/**
 * Presentation model for the Platform surface (board 38).
 *
 * Platform reads one live contract, `operator.platform.health.v1`, and nothing
 * else. Every value below is either a field that snapshot carried or an explicit
 * "Not reported"; the page has no history, no incident feed, no SLO series and no
 * capacity read, and it draws none of them.
 *
 * A zero is a claim: `dlq_depth: 0` is printed as `0` only because the snapshot
 * returned it, and `null` is always printed as "Not reported".
 */

export const PLATFORM_CONTRACT = "operator.platform.health.v1"

export type PlatformDependencyTone = "ok" | "warn" | "crit" | "neutral"

export type PlatformDependencyRow = {
  code: string
  label: string
  status: PlatformDependencyStatus
  statusLabel: string
  /** Board 38's Latency column. The contract carries no latency, so the board's `—` is used. */
  latency: string
  /** Board 38's Role column: a fixed label for a known dependency, `—` for one the board does not name. */
  role: string
  tone: PlatformDependencyTone
}

/**
 * The Role column, keyed by the dependency code the snapshot reports.
 *
 * A role is a description of a known dependency, not a measurement, so it is a
 * UI label like the display name. A code this map does not know gets `—`: the
 * page does not guess what an unlisted dependency does.
 */
export const PLATFORM_DEPENDENCY_ROLES: Record<string, string> = {
  postgres: "Primary store",
  database: "Primary store",
  vector_index: "Recall",
  clickhouse: "Projections and analytics",
  object_store: "Capture payloads",
  redis: "Cache and streams",
  event_stream: "Live tail",
  provider_gateway: "Model calls",
  relay: "Evidence delivery",
  auth: "Token validation",
  auth_grpc: "Token validation",
}

/** The board's dash for a value the snapshot did not report. */
const NOT_REPORTED_DASH = "—"

export const DEPENDENCY_TONE: Record<PlatformDependencyStatus, PlatformDependencyTone> = {
  ok: "ok",
  degraded: "warn",
  unavailable: "crit",
}

export function platformDependencyRows(health: PublicPlatformHealth | null): PlatformDependencyRow[] {
  return sortPlatformDependencies(platformDependencyEntries(health)).map(([code, status]) => ({
    code,
    label: platformDependencyName(code),
    status,
    statusLabel: platformDependencyStatusLabel(status),
    latency: NOT_REPORTED_DASH,
    role: PLATFORM_DEPENDENCY_ROLES[code] ?? NOT_REPORTED_DASH,
    tone: DEPENDENCY_TONE[status],
  }))
}

export function platformStaleness(observedAt: string | null, nowMs: number | null): LiveStaleness {
  return liveStaleness(observedAt, nowMs, PLATFORM_STALE_AFTER_SECONDS)
}

/* ------------------------------------------------------------------ */
/* Verdict                                                             */
/* ------------------------------------------------------------------ */

export type PlatformVerdict = {
  tone: "ok" | "warning" | "muted"
  text: string
  caveat: string | null
}

/**
 * The verdict text is frozen: the live suite asserts the degraded sentence
 * character for character, so it is the one string an edit must not reword.
 */
export function platformVerdict(input: {
  health: PublicPlatformHealth | null
  readiness: PlatformReadinessState
  staleness: LiveStaleness
  failureDetail: string | null
}): PlatformVerdict {
  const { readiness, staleness } = input

  if (readiness === "auth") {
    return {
      tone: "muted",
      text: "Sign in to read platform health.",
      caveat: "Nothing is substituted for an unverified session",
    }
  }

  if (readiness === "loading") {
    return { tone: "muted", text: "Reading the platform snapshot.", caveat: null }
  }

  if (!input.health) {
    return {
      tone: "warning",
      text: "Platform snapshot unavailable.",
      caveat: "No values are inferred for the gap",
    }
  }

  if (readiness === "no-checks") {
    return {
      tone: "warning",
      text: "The snapshot resolved but reported no dependency checks.",
      caveat: "An empty report is not a healthy report",
    }
  }

  const counts = platformDependencyCounts(platformDependencyEntries(input.health))
  const findings = counts.degraded + counts.unavailable

  if (readiness === "blocked") {
    const also = counts.degraded > 0 ? ` and ${counts.degraded} degraded` : ""
    return {
      tone: "warning",
      text: `${counts.unavailable} of ${counts.total} dependencies are reported unavailable${also}.`,
      caveat: staleness.stale ? `Snapshot is ${staleness.asSpan}` : "Read once, at one moment",
    }
  }

  if (readiness === "degraded") {
    const mode = input.health.degraded_mode ? " and the platform reports serving in degraded mode" : ""
    return {
      tone: "warning",
      text: `${findings} of ${counts.total} dependencies are not reporting ok${mode}.`,
      caveat: staleness.stale ? `Snapshot is ${staleness.asSpan}` : null,
    }
  }

  return {
    tone: "ok",
    text: `All ${counts.total} reported dependencies are ok and degraded mode is off.`,
    caveat: staleness.stale ? `Snapshot is ${staleness.asSpan}` : "Observation, not certification",
  }
}

/* ------------------------------------------------------------------ */
/* Signal strip (board 38's six figures)                               */
/* ------------------------------------------------------------------ */

export type PlatformSignalTone = "default" | "warning" | "critical" | "success" | "muted"

export type PlatformSignal = {
  id: string
  label: string
  value: string
  /** Board 38's delta line under the value. A field the snapshot did not report carries none. */
  delta: string | null
  deltaTone: "default" | "ok" | "warn" | "crit" | "muted"
  tone: PlatformSignalTone
}

const BACKUP_DATE = (value: string | null): string | null => (value ? formatGovernShortDate(value) : null)

/**
 * The six tile figures, in board 38's order. Each tile is the board's label, the
 * value the snapshot carried, and the board's own delta line where one is
 * derivable; a null field is "Not reported", never a zero.
 */
export function platformSignals(input: { health: PublicPlatformHealth | null }): PlatformSignal[] {
  const health = input.health
  const counts = platformDependencyCounts(platformDependencyEntries(health))
  const drill = readRestoreDrill(health?.last_restore_drill)

  return [
    {
      id: "ingestion-lag",
      label: "Ingestion lag",
      value: health?.ingestion_lag_seconds == null ? "Not reported" : formatSeconds(health.ingestion_lag_seconds),
      delta: null,
      deltaTone: "default",
      tone: "default",
    },
    {
      id: "dlq-depth",
      label: "DLQ depth",
      value: health?.dlq_depth == null ? "Not reported" : formatGovernNumber(health.dlq_depth),
      delta:
        health?.dlq_depth == null ? null : health.dlq_depth > 0 ? `${formatGovernNumber(health.dlq_depth)} parked` : "no dead letters",
      deltaTone: health?.dlq_depth != null && health.dlq_depth > 0 ? "warn" : "ok",
      tone: health?.dlq_depth != null && health.dlq_depth > 0 ? "warning" : "default",
    },
    {
      id: "outbox-sequence",
      label: "Outbox sequence",
      value:
        health?.outbox_max_aggregate_seq == null
          ? "Not reported"
          : formatGovernNumber(health.outbox_max_aggregate_seq),
      delta: health?.outbox_max_aggregate_seq == null ? null : "latest committed",
      deltaTone: "muted",
      tone: "default",
    },
    {
      id: "dependencies",
      label: "Dependencies ok",
      value: health ? `${formatGovernNumber(counts.ok)} of ${formatGovernNumber(counts.total)}` : "Not reported",
      delta: health
        ? counts.degraded > 0
          ? `${formatGovernNumber(counts.degraded)} degraded`
          : counts.unavailable > 0
            ? `${formatGovernNumber(counts.unavailable)} unavailable`
            : null
        : null,
      deltaTone: counts.unavailable > 0 ? "crit" : counts.degraded > 0 ? "warn" : "ok",
      tone: counts.unavailable > 0 ? "critical" : counts.degraded > 0 ? "warning" : health ? "success" : "muted",
    },
    {
      id: "last-backup",
      label: "Last backup",
      value: health?.last_backup_at ? formatGovernClock(health.last_backup_at) : "Not recorded",
      delta: BACKUP_DATE(health?.last_backup_at ?? null),
      deltaTone: "muted",
      tone: health?.last_backup_at ? "default" : "muted",
    },
    {
      id: "restore-drill",
      label: "Restore drill",
      value: drill.status ?? (drill.recorded ? "Not reported" : "none"),
      delta: drill.status
        ? drill.completedAt
          ? formatGovernShortDate(drill.completedAt)
          : null
        : "recovery unproven",
      deltaTone: drill.status?.toLowerCase() === "passed" ? "muted" : "crit",
      tone: drill.status?.toLowerCase() === "passed" ? "default" : "warning",
    },
  ]
}

/* ------------------------------------------------------------------ */
/* Trend panels — the contract carries no series                       */
/* ------------------------------------------------------------------ */

export type PlatformTrend = {
  id: string
  title: string
  /** The board's subtitle, using the one current value the contract does carry, if any. */
  sub: string
  reason: string
  source: string
}

export const PLATFORM_TREND_SOURCE = "operator.platform.history.v1"

/**
 * Board 38 draws three series. `operator.platform.health.v1` carries one value
 * per field and no timestamped points, so each panel is an explicit gap: the
 * title and the current value where one exists, and the contract a chart needs.
 */
export function platformTrends(health: PublicPlatformHealth | null): PlatformTrend[] {
  return [
    {
      id: "ingestion-lag",
      title: "Ingestion lag",
      sub:
        health?.ingestion_lag_seconds == null
          ? "current value not reported"
          : `now ${formatSeconds(health.ingestion_lag_seconds)}`,
      reason: "one reading, no series",
      source: PLATFORM_TREND_SOURCE,
    },
    {
      id: "clickhouse-latency",
      title: "ClickHouse latency",
      sub: "dependency state only",
      reason: "a status word, not a latency",
      source: PLATFORM_TREND_SOURCE,
    },
    {
      id: "outbox-rate",
      title: "Outbox rate",
      sub:
        health?.outbox_max_aggregate_seq == null
          ? "watermark not reported"
          : `watermark ${formatGovernNumber(health.outbox_max_aggregate_seq)}`,
      reason: "a position, not a rate",
      source: PLATFORM_TREND_SOURCE,
    },
  ]
}

/* ------------------------------------------------------------------ */
/* Gaps — signals the design shows and no contract serves              */
/* ------------------------------------------------------------------ */

export type PlatformGap = { label: string; reason: string; source: string }

export const PLATFORM_GAPS: PlatformGap[] = [
  {
    label: "Check latency history",
    reason: "one result per check, not how long it took",
    source: "operator.platform.history.v1",
  },
  {
    label: "Availability over a window",
    reason: "one ok is not uptime; no window is served",
    source: "operator.platform.history.v1",
  },
  {
    label: "Error budget",
    reason: "no service objective is connected",
    source: "operator.slo.history.v1",
  },
  {
    label: "Incident summary",
    reason: "incident ownership lives outside this contract",
    source: "operator.incidents.list.v1",
  },
  {
    label: "Capacity and saturation",
    reason: "depth and lag only; no headroom or limits",
    source: "operator.platform.capacity",
  },
  {
    label: "Per-dependency latency",
    reason: "status only; no per-dependency latency",
    source: "operator.platform.dependency.v1",
  },
  {
    label: "Per-dependency role",
    reason: "the contract does not state a role",
    source: "operator.platform.dependency.v1",
  },
]

/* ------------------------------------------------------------------ */
/* Queue / pipeline and recovery readouts                              */
/* ------------------------------------------------------------------ */

/** Structural copy of `IxKvItem`, so this pure module needs no SFC import. */
export type PlatformKvItem = {
  label: string
  value: string
  mono?: boolean
  tone?: "default" | "ok" | "warn" | "crit" | "muted"
}

export function platformQueueItems(health: PublicPlatformHealth | null): PlatformKvItem[] {
  return [
    {
      label: "Dead-letter depth",
      value: health?.dlq_depth == null ? "Not reported" : formatGovernNumber(health.dlq_depth),
      mono: true,
      tone: health?.dlq_depth != null && health.dlq_depth > 0 ? "warn" : "default",
    },
    {
      label: "Ingestion lag",
      value: health?.ingestion_lag_seconds == null ? "Not reported" : formatSeconds(health.ingestion_lag_seconds),
      mono: true,
    },
    {
      label: "Outbox sequence",
      value:
        health?.outbox_max_aggregate_seq == null
          ? "Not reported"
          : formatGovernNumber(health.outbox_max_aggregate_seq),
      mono: true,
    },
    {
      label: "Serving mode",
      value: health ? (health.degraded_mode ? "Degraded" : "Normal") : "Not reported",
      tone: health?.degraded_mode ? "warn" : "default",
    },
  ]
}

/**
 * `last_restore_drill` is a free-form object on the contract; it has no recorded shape.
 * Only fields that read as the expected type are used, and the keys that came back are listed
 * so an operator can see what the platform actually sent.
 */
export type RestoreDrillReading = {
  recorded: boolean
  status: string | null
  completedAt: string | null
  durationSeconds: number | null
  keys: string[]
}

export function readRestoreDrill(drill: Record<string, unknown> | null | undefined): RestoreDrillReading {
  if (!drill) return { recorded: false, status: null, completedAt: null, durationSeconds: null, keys: [] }
  const status = drill.status
  const completedAt = drill.completed_at
  const duration = drill.duration_seconds
  return {
    recorded: true,
    status: typeof status === "string" && status.trim() ? status.trim() : null,
    completedAt:
      typeof completedAt === "string" && !Number.isNaN(Date.parse(completedAt)) ? completedAt : null,
    durationSeconds: typeof duration === "number" && Number.isFinite(duration) ? duration : null,
    keys: Object.keys(drill),
  }
}

/**
 * The reconciliation panel's readout: board 38's four Recovery rows, each one a
 * field the snapshot returned.
 */
export function platformRecoveryItems(health: PublicPlatformHealth | null): PlatformKvItem[] {
  const drill = readRestoreDrill(health?.last_restore_drill)
  return [
    {
      label: "Last backup",
      value: health?.last_backup_at ? formatGovernStamp(health.last_backup_at) : "Not recorded",
      mono: true,
      tone: health?.last_backup_at ? "default" : "muted",
    },
    {
      label: "Retention",
      value: health ? `${formatGovernNumber(health.retention_horizon_days)} d` : "Not reported",
      mono: true,
    },
    {
      label: "Restore drill",
      value: drill.status ?? (drill.recorded ? "Not reported" : "none recorded"),
      mono: true,
      tone: drill.status?.toLowerCase() === "passed" ? "default" : "warn",
    },
    {
      label: "Deploy",
      value: health?.deploy_image_digest ? shortDigest(health.deploy_image_digest) : "Not recorded",
      mono: true,
      tone: health?.deploy_image_digest ? "default" : "muted",
    },
  ]
}

/* ------------------------------------------------------------------ */
/* Header copy                                                         */
/* ------------------------------------------------------------------ */

export const PLATFORM_TABS: { id: string; label: string }[] = [
  { id: "dependencies", label: "Health overview" },
  { id: "pipeline", label: "Ingestion and outbox" },
  { id: "recovery", label: "Recovery and deployment" },
  { id: "raw", label: "Snapshot payload" },
]

/** The header's one-line scope: every field is platform-wide, none is tenant data. */
export const PLATFORM_COVERAGE = "1 live contract"
