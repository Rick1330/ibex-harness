import {
  resolveSurfaceResult,
  type SurfaceDataStatus,
  type SurfaceResolution,
  type SurfaceSource,
} from "@/lib/surface-data"
import type { ProposedDirectiveBody, ProposedDirectiveDiff } from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The proposed-contract half of the Directives pages (plan D1/D2).
 *
 * `operator.directives.read.v1` and `.get.v1` are live surfaces, but they are
 * metadata-only: they carry version identity, the live pointer, counters and a
 * usage window. They carry **no** instruction text and no diff, and no route
 * serves either. Those shapes are modelled by `app/lib/v2-contracts/directive`
 * and handed to the views through the seam's pure resolver with
 * `availability: "preview"`, so the resolution is always reported as `fixture`
 * and every panel that renders it carries "Proposed contract" — never "Live".
 *
 * Two rules keep that honest:
 *
 * - the fixture names **one** directive (`dir_support_concierge`) and one version
 *   pair (`v13 → v14`). A view renders it beside a live record only with
 *   `proposedDirectiveMismatch` printed, the way the agent directive tab labels
 *   its fixture, so no reader is told the text belongs to the directive they
 *   opened;
 * - a live surface never falls back to this fixture: a failed read renders the
 *   error verdict and no proposed panel.
 *
 * This is the only module that imports the directive fixtures.
 */

export const DIRECTIVE_CONTENT_CONTRACT = "v2-contracts/directive"

function proposed<T>(options: {
  cacheKey: string
  surfaceKey: SurfaceKey
  fixture: T
  what: string
}): SurfaceResolution<T> {
  const data = useAsyncData<SurfaceResolution<T>>(
    `proposed-contract:${options.cacheKey}`,
    () =>
      resolveSurfaceResult<T>({
        surfaceKey: options.surfaceKey,
        availability: "preview",
        readLive: async () => {
          throw new Error(`${options.what} is not part of a served contract yet.`)
        },
        fixture: () => options.fixture,
      }),
    { immediate: true, server: true, watch: [] },
  )
  return (
    data.data.value ?? {
      status: "fixture",
      data: options.fixture,
      source: { kind: "fixture", surfaceKey: options.surfaceKey, label: "Preview · fixtures" },
      error: null,
    }
  )
}

export type ProposedDirective = {
  body: ProposedDirectiveBody
  diff: ProposedDirectiveDiff
  status: SurfaceDataStatus
  source: SurfaceSource
}

/** The proposed directive contract, resolved once per request. */
export function useProposedDirective(): ProposedDirective {
  const resolution = proposed<{ body: ProposedDirectiveBody; diff: ProposedDirectiveDiff }>({
    cacheKey: "directives-content",
    surfaceKey: "directives",
    fixture: { body: fixtures.directiveBody, diff: fixtures.directiveDiff },
    what: "Directive text and diffs",
  })
  const bundle = resolution.data ?? { body: fixtures.directiveBody, diff: fixtures.directiveDiff }
  return { ...bundle, status: resolution.status, source: resolution.source }
}

export type DirectiveCoverage = {
  /** The proposed body names this directive and this agent. */
  coversRecord: boolean
  /** The proposed diff names this directive and this version pair. */
  coversPair: boolean
  /** The version pair the live record would compare, when one exists. */
  pair: { from: number; to: number } | null
}

export function directiveCoverage(
  body: ProposedDirectiveBody,
  diff: ProposedDirectiveDiff,
  detail: PublicOperatorDirectiveDetail | null,
  pair: { from: number; to: number } | null,
): DirectiveCoverage {
  if (!detail) return { coversRecord: false, coversPair: false, pair }
  return {
    coversRecord: body.directive_id === detail.id && body.agent_id === detail.agent_id,
    coversPair:
      pair !== null &&
      diff.directive_id === detail.id &&
      diff.from_version === `v${pair.from}` &&
      diff.to_version === `v${pair.to}`,
    pair,
  }
}

/**
 * What the proposed contract covers, when it does not cover the open record.
 *
 * A labelled fixture must say whose record it models. This is the same
 * statement the agent directive tab prints, with the directive's own numbers.
 */
export function proposedDirectiveMismatch(
  body: ProposedDirectiveBody,
  diff: ProposedDirectiveDiff,
  detail: PublicOperatorDirectiveDetail | null,
  coverage: DirectiveCoverage,
): string | null {
  if (!detail) return null
  if (coverage.coversRecord && coverage.coversPair) return null
  const pair = coverage.pair ? `v${coverage.pair.from} → v${coverage.pair.to}` : "no version pair"
  const proposed = `${body.directive_id} · ${diff.from_version} → ${diff.to_version}`
  const which = coverage.coversRecord ? "the diff" : "the text and diff"
  return `Directive text has no served route. ${capitalise(which)} here ${
    coverage.coversRecord ? "is" : "are"
  } the labelled fixture for the proposed ${DIRECTIVE_CONTENT_CONTRACT} contract (${proposed}), not this directive's ${pair}.`
}

function capitalise(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1)
}

/**
 * The readable instruction text.
 *
 * Empty text is reported as absent, not as an empty body: `text_captured=false`
 * means the capture policy did not store it, and rendering an empty block would
 * claim a version with no instructions exists.
 */
export function readableDirectiveText(body: ProposedDirectiveBody): { text: string | null; reason: string | null } {
  if (!body.text_captured) {
    return { text: null, reason: "not captured: the capture policy stored no instruction text for this version" }
  }
  if (body.text.trim() === "") {
    return { text: null, reason: "captured as empty: the version stored no instruction text" }
  }
  return { text: body.text, reason: null }
}

export type DirectiveDiffViewLine = {
  key: string
  kind: "same" | "added" | "removed"
  sign: " " | "+" | "−"
  tone: "same" | "added" | "removed"
  label: string
  left: number | null
  right: number | null
  text: string
}

/** The proposed diff as render rows; `label` spells the change out for a screen reader. */
export function directiveDiffLines(diff: ProposedDirectiveDiff): DirectiveDiffViewLine[] {
  return diff.lines.map((line, index) => ({
    key: `${index}-${line.kind}`,
    kind: line.kind,
    sign: line.kind === "added" ? "+" : line.kind === "removed" ? "−" : " ",
    tone: line.kind,
    label: line.kind === "added" ? "added" : line.kind === "removed" ? "removed" : "unchanged",
    left: line.left,
    right: line.right,
    text: line.text,
  }))
}

/** The pair the proposed diff describes, spelled the way the panel title wants it. */
export function proposedDiffTitle(diff: ProposedDirectiveDiff): string {
  return `${diff.from_version} → ${diff.to_version}`
}

/**
 * Added and removed counts, counted from the lines that are rendered.
 *
 * The proposed contract also carries `added`/`removed` counters; the fixture's
 * counters disagree with its own line list (two added lines, one counter), and a
 * panel that printed "+1" above two `+` lines would be lying about what it shows.
 * Counting the lines is exact by construction.
 */
export function directiveDiffCounts(diff: ProposedDirectiveDiff): { added: number; removed: number } {
  let added = 0
  let removed = 0
  for (const line of diff.lines) {
    if (line.kind === "added") added += 1
    if (line.kind === "removed") removed += 1
  }
  return { added, removed }
}
