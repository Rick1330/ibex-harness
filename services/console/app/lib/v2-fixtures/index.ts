import { auditEntriesFixture } from "./audit"
import { contentModeStateFixture, costFixture, timeRangeStateFixture } from "./chrome"
import { conversationFixture } from "./conversation"
import { directiveBodyFixture, directiveDiffFixture } from "./directive"
import { memoryContentFixture, memoryEventsFixture, memoryLineageFixture, retrievalListFixture } from "./memory"
import { sessionsTimeseriesFixture } from "./timeseries"
import { tracePayloadFixture } from "./trace"

/**
 * Labelled fixtures for the proposed v2 contracts.
 *
 * Fixtures are typed against `app/lib/v2-contracts`, so a schema change fails the
 * fixture test rather than drifting. Pages pass one of these to
 * `useSurfaceData({ fixture })`; a component must never import a fixture module
 * directly, and a live surface never receives one.
 *
 * These are not one-per-surface preview fixtures (`*-preview.ts`), so they are
 * registered separately in `app/lib/preview-fixtures.ts` and are not in
 * `PREVIEW_FIXTURE_FILES`.
 */
export const fixtures = {
  conversation: conversationFixture,
  memoryContent: memoryContentFixture,
  memoryEvents: memoryEventsFixture,
  memoryLineage: memoryLineageFixture,
  retrievals: retrievalListFixture,
  directiveBody: directiveBodyFixture,
  directiveDiff: directiveDiffFixture,
  tracePayload: tracePayloadFixture,
  sessionsTimeseries: sessionsTimeseriesFixture,
  contentModeState: contentModeStateFixture,
  timeRangeState: timeRangeStateFixture,
  cost: costFixture,
  auditEntries: auditEntriesFixture,
} as const

export type FixtureKey = keyof typeof fixtures

export {
  auditEntriesFixture,
  contentModeStateFixture,
  conversationFixture,
  costFixture,
  directiveBodyFixture,
  directiveDiffFixture,
  memoryContentFixture,
  memoryEventsFixture,
  memoryLineageFixture,
  retrievalListFixture,
  sessionsTimeseriesFixture,
  timeRangeStateFixture,
  tracePayloadFixture,
}
