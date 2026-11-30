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
  formatGovernDate,
  formatGovernNumber,
  formatGovernShortDate,
  formatGovernStamp,
  shortDigest,
} from "@/lib/govern-format"
import { formatLiveRelative, liveStaleness, type LiveStaleness } from "@/lib/live-format"

/**
 * Presentation model for the Platform surface (board 38).
 *
 * Platform reads one live contract, `operator.platform.health.v1`, and nothing
 * else. Every value below is either a field that snapshot carried or an explicit
 * "Not reported"; the page has no history, no incident feed, no SLO series and no
 * capacity read, and it draws none of them. Those absences are enumerated in
 * `PLATFORM_GAPS` so each one renders as a labelled `IxNotExposed` row rather
 * than a plausible zero.
 *
 * A zero is a claim: `dlq_depth: 0` is printed as `0` only because the snapshot
 * returned it, and `null` is always printed as "Not reported".
 */

export const PLATFORM_CONTRACT = "operator.platform.health.v1"

/** What each dependency status means in the platform's own words, so a row can be read without a legend. */
export const DEPENDENCY_STATUS_MEANING: Record<PlatformDependencyStatus, string> = {
  ok: "The platform's own check passed when this snapshot was taken.",
  degraded: "The check completed with a problem: reachable, but not serving normally.",
  unavailable: "The check did not pass. The platform reports the dependency as not reachable.",
}

export type PlatformDependencyTone = "ok" | "warn" | "crit" | "neutral"

export type PlatformDependencyRow = {
  code: string
  label: string
  status: PlatformDependencyStatus
  statusLabel: string
  /** Severity only exists when the status is a finding; `ok` produces none. */
  meaning: string
  tone: PlatformDependencyTone
}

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
    meaning: DEPENDENCY_STATUS_MEANING[status],
    tone: DEPENDENCY_TONE[status],
  }))
}

export function platformStaleness(observedAt: string | null, nowMs: number | null): LiveStaleness {
  return liveStaleness(observedAt, nowMs, PLATFORM_STALE_AFTER_SECONDS)
}

/** The freshness sentence a tile carries: read when, and whether that is still inside the bound. */
export function platformFreshness(health: PublicPlatformHealth | null, staleness: LiveStaleness): string {
  if (!health) return "no snapshot read"
  const bound = `${PLATFORM_STALE_AFTER_SECONDS / 60} min`
  return staleness.stale ? `read ${staleness.label} · stale after ${bound}` : `read ${staleness.label}`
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
  unit: string | null
  /** Supporting line under the value: what the figure means, never a delta the contract does not carry. */
  helper: string
  tone: PlatformSignalTone
  /** The field inside `PLATFORM_CONTRACT` the figure came from. */
  field: string
  /** Read time and staleness, shared by every tile in one snapshot. */
  freshness: string
}

const BACKUP_DATE = (value: string | null): string => (value ? formatGovernShortDate(value) : "no snapshot")

/**
 * The six tile figures, in the board's order. Each tile names the contract field
 * it reads and the freshness of the snapshot, so a stale strip cannot look
 * current. A null field is "Not reported", never a zero.
 */
export function platformSignals(input: {
  health: PublicPlatformHealth | null
  staleness: LiveStaleness
}): PlatformSignal[] {
  const health = input.health
  const counts = platformDependencyCounts(platformDependencyEntries(health))
  const freshness = platformFreshness(health, input.staleness)
  const drill = readRestoreDrill(health?.last_restore_drill)
  const none = "No snapshot was read on this visit."

  return [
    {
      id: "ingestion-lag",
      label: "Ingestion lag",
      value: health?.ingestion_lag_seconds == null ? "Not reported" : formatSeconds(health.ingestion_lag_seconds),
      unit: null,
      helper: !health
        ? none
        : health.ingestion_lag_seconds == null
          ? "ingestion_lag_seconds was null in this snapshot."
          : "One reading at observation time, not a trend.",
      tone: "default",
      field: "ingestion_lag_seconds",
      freshness,
    },
    {
      id: "dlq-depth",
      label: "DLQ depth",
      value: health?.dlq_depth == null ? "Not reported" : formatGovernNumber(health.dlq_depth),
      unit: null,
      helper: !health
        ? none
        : health.dlq_depth == null
          ? "dlq_depth was null in this snapshot."
          : health.dlq_depth > 0
            ? "Items the platform parked for handling."
            : "Reported empty at observation time.",
      tone: health?.dlq_depth != null && health.dlq_depth > 0 ? "warning" : "default",
      field: "dlq_depth",
      freshness,
    },
    {
      id: "outbox-sequence",
      label: "Outbox sequence",
      value:
        health?.outbox_max_aggregate_seq == null
          ? "Not reported"
          : formatGovernNumber(health.outbox_max_aggregate_seq),
      unit: null,
      helper: !health
        ? none
        : health.outbox_max_aggregate_seq == null
          ? "outbox_max_aggregate_seq was null in this snapshot."
          : "A position, not a throughput.",
      tone: "default",
      field: "outbox_max_aggregate_seq",
      freshness,
    },
    {
      id: "dependencies",
      label: "Dependencies ok",
      value: health ? `${formatGovernNumber(counts.ok)} of ${formatGovernNumber(counts.total)}` : "Not reported",
      unit: null,
      helper: health
        ? `${formatGovernNumber(counts.degraded)} degraded · ${formatGovernNumber(counts.unavailable)} unavailable`
        : "dependency_health was not read.",
      tone: counts.unavailable > 0 ? "critical" : counts.degraded > 0 ? "warning" : health ? "success" : "muted",
      field: "dependency_health",
      freshness,
    },
    {
      id: "last-backup",
      label: "Last backup",
      value: health?.last_backup_at ? formatGovernClock(health.last_backup_at) : "Not recorded",
      unit: null,
      helper: BACKUP_DATE(health?.last_backup_at ?? null),
      tone: health?.last_backup_at ? "default" : "muted",
      field: "last_backup_at",
      freshness,
    },
    {
      id: "restore-drill",
      label: "Restore drill",
      value: drill.status ?? (drill.recorded ? "Status unreadable" : "Not recorded"),
      unit: null,
      helper: drill.status
        ? drill.completedAt
          ? formatGovernDate(drill.completedAt)
          : "A drill record exists."
        : "No drill on record · restorability unproven.",
      tone: drill.status?.toLowerCase() === "passed" ? "default" : "warning",
      field: "last_restore_drill",
      freshness,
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

export const PLATFORM_TREND_SOURCE = "operator.timeseries.read"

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
      reason:
        "the snapshot carries one reading, not a bucket series; a line needs points with a window and a bucket width",
      source: PLATFORM_TREND_SOURCE,
    },
    {
      id: "clickhouse-latency",
      title: "ClickHouse latency",
      sub: "dependency state only",
      reason:
        "dependency_health reports a status word for ClickHouse, not a request latency, and no series is served",
      source: PLATFORM_TREND_SOURCE,
    },
    {
      id: "outbox-rate",
      title: "Outbox rate",
      sub:
        health?.outbox_max_aggregate_seq == null
          ? "watermark not reported"
          : `watermark ${formatGovernNumber(health.outbox_max_aggregate_seq)}`,
      reason:
        "the contract reports the highest committed aggregate sequence, which is a position; a rate needs two observations over time",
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

export type PlatformField = {
  label: string
  value: string
  /** Where the value came from, or why it is missing. */
  detail: string
  tone: "default" | "warning" | "muted"
}

export function platformPipelineFields(health: PublicPlatformHealth | null): PlatformField[] {
  return [
    {
      label: "Ingestion lag",
      value: health?.ingestion_lag_seconds == null ? "Not reported" : formatSeconds(health.ingestion_lag_seconds),
      detail:
        health?.ingestion_lag_seconds == null
          ? "ingestion_lag_seconds was null in this snapshot. Nothing is carried over from an earlier read."
          : "ingestion_lag_seconds as the platform reported it, for this one observation.",
      tone: health?.ingestion_lag_seconds == null ? "muted" : "default",
    },
    {
      label: "Dead-letter queue depth",
      value: health?.dlq_depth == null ? "Not reported" : formatGovernNumber(health.dlq_depth),
      detail:
        health?.dlq_depth == null
          ? "dlq_depth was null in this snapshot."
          : "dlq_depth counts items the platform parked. Their contents and failure reasons are not part of this contract.",
      tone: health?.dlq_depth != null && health.dlq_depth > 0 ? "warning" : health?.dlq_depth == null ? "muted" : "default",
    },
    {
      label: "Outbox watermark",
      value:
        health?.outbox_max_aggregate_seq == null
          ? "Not reported"
          : formatGovernNumber(health.outbox_max_aggregate_seq),
      detail:
        health?.outbox_max_aggregate_seq == null
          ? "outbox_max_aggregate_seq was null in this snapshot."
          : "The highest aggregate sequence the outbox had reached at observation time. It is a position, not a throughput.",
      tone: health?.outbox_max_aggregate_seq == null ? "muted" : "default",
    },
    {
      label: "Serving mode",
      value: health ? (health.degraded_mode ? "Degraded" : "Normal") : "Not reported",
      detail: health
        ? "degraded_mode is set by the platform and is independent of the dependency checks, so it can be true while every check reads ok."
        : "No snapshot, so no mode.",
      tone: health?.degraded_mode ? "warning" : "default",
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

export function platformRecoveryFields(
  health: PublicPlatformHealth | null,
  nowMs: number | null,
): PlatformField[] {
  const drill = readRestoreDrill(health?.last_restore_drill)
  const status = drill.status
  const statusTone: PlatformField["tone"] =
    status?.toLowerCase() === "passed" ? "default" : status?.toLowerCase() === "failed" ? "warning" : "muted"

  return [
    {
      label: "Last backup",
      value: health?.last_backup_at ? formatGovernStamp(health.last_backup_at) : "Not recorded",
      detail: health?.last_backup_at
        ? `Reported by the snapshot · ${formatLiveRelative(health.last_backup_at, nowMs)}`
        : "last_backup_at was null. No earlier snapshot is reused to fill it in.",
      tone: health?.last_backup_at ? "default" : "muted",
    },
    {
      label: "Restore drill status",
      value: status ?? (drill.recorded ? "Recorded, status unreadable" : "Not recorded"),
      detail: status
        ? `The drill record came back with status "${status}". The console has no recorded vocabulary for this field, so it is printed as received.`
        : drill.recorded
          ? `A drill record exists with keys ${drill.keys.join(", ") || "none"}; none of them is a readable status.`
          : "last_restore_drill was null. A backup that has never been restored is not proven restorable.",
      tone: status ? statusTone : "muted",
    },
    {
      label: "Restore drill completed",
      value: drill.completedAt ? formatGovernStamp(drill.completedAt) : "Not recorded",
      detail: drill.completedAt
        ? `Reported by the snapshot · ${formatLiveRelative(drill.completedAt, nowMs)}`
        : "The drill record carried no parseable completed_at.",
      tone: drill.completedAt ? "default" : "muted",
    },
    {
      label: "Restore drill duration",
      value: drill.durationSeconds == null ? "Not recorded" : formatSeconds(drill.durationSeconds),
      detail:
        drill.durationSeconds == null
          ? "The drill record carried no numeric duration_seconds."
          : "duration_seconds as reported for that drill.",
      tone: drill.durationSeconds == null ? "muted" : "default",
    },
    {
      label: "Retention horizon",
      value: health ? `${formatGovernNumber(health.retention_horizon_days)} days` : "Not reported",
      detail: health
        ? "retention_horizon_days is a configured value the platform echoes. Nothing here verifies that retention was enforced."
        : "No snapshot, so no horizon.",
      tone: "default",
    },
  ]
}

/** The reconciliation panel's readout: four facts, each derived from one contract field. */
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
      label: "Retention horizon",
      value: health ? `${formatGovernNumber(health.retention_horizon_days)} days` : "Not reported",
      mono: true,
    },
    {
      label: "Restore drill",
      value: drill.status ?? (drill.recorded ? "Recorded, status unreadable" : "Not recorded"),
      mono: true,
      tone: drill.status?.toLowerCase() === "passed" ? "default" : "warn",
    },
    {
      label: "Deploy digest",
      value: health?.deploy_image_digest ? shortDigest(health.deploy_image_digest) : "Not recorded",
      mono: true,
      tone: health?.deploy_image_digest ? "default" : "muted",
    },
  ]
}

export type PlatformDigest = {
  reported: boolean
  value: string | null
  detail: string
}

export function platformDigest(health: PublicPlatformHealth | null): PlatformDigest {
  const value = health?.deploy_image_digest ?? null
  return {
    reported: Boolean(value),
    value,
    detail: value
      ? "deploy_image_digest as the platform reported it. The console cannot resolve a digest to a build, a release, or a set of changes."
      : "deploy_image_digest was null, so this snapshot does not say which build is deployed.",
  }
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

export const PLATFORM_NOTES: { lead: string; body: string }[] = [
  {
    lead: "One contract, one read.",
    body: "Every value on this page comes from a single operator.platform.health.v1 snapshot taken when the page was read. There is no second source to compare it with and no history to blend into it.",
  },
  {
    lead: "A dependency status is the platform's own check result.",
    body: "It is not a certification, a probe run by the console, or a measurement of user impact. The console re-reads it; it does not verify it.",
  },
  {
    lead: "Null means not recorded, never zero.",
    body: "A null backup time, drill, digest or watermark is shown as not recorded. Absence is reported as absence and is never filled from the previous snapshot.",
  },
  {
    lead: "Staleness is measured from the reported observation time.",
    body: `A snapshot older than ${PLATFORM_STALE_AFTER_SECONDS / 60} minutes is marked stale, and both live surfaces use that same bound so "stale" cannot mean two different ages.`,
  },
  {
    lead: "The restore drill has no fixed shape.",
    body: "last_restore_drill is an object the contract does not constrain. Only fields that arrive as the expected type are read; the rest are listed by key so nothing is silently dropped.",
  },
]

/** The header's one-line scope: every field is platform-wide, none is tenant data. */
export const PLATFORM_COVERAGE = "1 live contract read · no history, incident, SLO, or capacity contract connected"
