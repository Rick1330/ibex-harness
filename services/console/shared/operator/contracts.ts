/**
 * Console facade over the generated operator contracts.
 *
 * Types and runtime Zod validators are generated from
 * `services/api/openapi.snapshot.json` by `pnpm --filter @ibex/console
 * generate:contracts`; `pnpm --filter @ibex/console check:contracts` fails CI
 * on drift. Console-specific privacy/projection rules live at the BFF
 * boundary (for example stripping org_id from D1 context/overview payloads),
 * never as copied field lists here.
 */
import type { z } from "zod"

import {
  zCursorPageOperatorAgent,
  zCursorPageOperatorMemory,
  zCursorPageOperatorSession,
  zErrorEnvelope,
  zEvidenceCapturePolicy,
  zEvidenceCompletenessCounts,
  zEvidenceDeliveryCounts,
  zEvidenceLegalHold,
  zEvidenceStatusCounts,
  zOperatorAgent,
  zOperatorContextResponse,
  zOperatorDirectiveDetail,
  zOperatorDirectivePage,
  zOperatorDirectiveSummary,
  zOperatorDirectiveUsage,
  zOperatorDirectiveVersion,
  zOperatorEvidenceDeletions,
  zOperatorEvidenceSummary,
  zOperatorMemory,
  zOperatorMemoryDetail,
  zOperatorMemoryLifecycle,
  zOperatorMemoryLifecycleEvent,
  zOperatorMemoryLineage,
  zOperatorMemoryLineageEdge,
  zOperatorMemoryLineageTarget,
  zOperatorOverviewResponse,
  zOperatorSession,
  zOperatorSessionDetail,
  zOperatorSessionLoginResponse,
  zOperatorSessionLogoutResponse,
  zOperatorSessionMeResponse,
  zOperatorSessionRefreshResponse,
  zOperatorSessionTurn,
  zOperatorTimeseriesPoint,
  zOperatorTimeseriesResponse,
  zOperatorTimeseriesSeries,
  zOperatorTraceDetailResponse,
  zOperatorTraceListItem,
  zOperatorTraceListResponse,
  zPaginationMeta,
  zPlatformHealthResponse,
  zSessionTurnEvidence,
  zStoreReceipt,
  zErasureJob,
} from "./generated/zod.gen"

/** Stable API error envelope shared by operator routes. */
export const ApiErrorSchema = zErrorEnvelope
export type ApiError = z.infer<typeof ApiErrorSchema>

export const PlatformHealthSchema = zPlatformHealthResponse
export type PlatformHealth = z.infer<typeof PlatformHealthSchema>

export const OperatorContextSchema = zOperatorContextResponse
export type OperatorContext = z.infer<typeof OperatorContextSchema>

export const OperatorOverviewSchema = zOperatorOverviewResponse
export type OperatorOverview = z.infer<typeof OperatorOverviewSchema>

export const OperatorTraceSchema = zOperatorTraceListItem
export type OperatorTrace = z.infer<typeof OperatorTraceSchema>

export const OperatorTraceListSchema = zOperatorTraceListResponse
export type OperatorTraceList = z.infer<typeof OperatorTraceListSchema>

export const OperatorTraceDetailSchema = zOperatorTraceDetailResponse
export type OperatorTraceDetail = z.infer<typeof OperatorTraceDetailSchema>

export const AgentStatusSchema = zOperatorAgent.shape.status
export type AgentStatus = z.infer<typeof AgentStatusSchema>

export const OperatorAgentSchema = zOperatorAgent
export type OperatorAgent = z.infer<typeof OperatorAgentSchema>

export const OperatorAgentPageSchema = zCursorPageOperatorAgent
export type OperatorAgentPage = z.infer<typeof OperatorAgentPageSchema>

export const MemoryStatusSchema = zOperatorMemory.shape.status
export type MemoryStatus = z.infer<typeof MemoryStatusSchema>

export const MemoryCategorySchema = zOperatorMemory.shape.category
export type MemoryCategory = z.infer<typeof MemoryCategorySchema>

export const OperatorMemorySchema = zOperatorMemory
export type OperatorMemory = z.infer<typeof OperatorMemorySchema>

export const MemoryRelationshipTypeSchema = zOperatorMemoryLineageEdge.shape.relationship_type
export type MemoryRelationshipType = z.infer<typeof MemoryRelationshipTypeSchema>

export const OperatorMemoryLineageEdgeSchema = zOperatorMemoryLineageEdge
export type OperatorMemoryLineageEdge = z.infer<typeof OperatorMemoryLineageEdgeSchema>

export const OperatorMemoryLineageTargetSchema = zOperatorMemoryLineageTarget
export type OperatorMemoryLineageTarget = z.infer<typeof OperatorMemoryLineageTargetSchema>

export const OperatorMemoryLineageSchema = zOperatorMemoryLineage
export type OperatorMemoryLineage = z.infer<typeof OperatorMemoryLineageSchema>

export const OperatorMemoryLifecycleEventSchema = zOperatorMemoryLifecycleEvent
export type OperatorMemoryLifecycleEvent = z.infer<typeof OperatorMemoryLifecycleEventSchema>

export const OperatorMemoryLifecycleSchema = zOperatorMemoryLifecycle
export type OperatorMemoryLifecycle = z.infer<typeof OperatorMemoryLifecycleSchema>

export const OperatorMemoryDetailSchema = zOperatorMemoryDetail
export type OperatorMemoryDetail = z.infer<typeof OperatorMemoryDetailSchema>

export const OperatorMemoryPageSchema = zCursorPageOperatorMemory
export type OperatorMemoryPage = z.infer<typeof OperatorMemoryPageSchema>

export const SessionStatusSchema = zOperatorSession.shape.status
export type SessionStatus = z.infer<typeof SessionStatusSchema>

export const SessionEvidenceCompletenessSchema = zSessionTurnEvidence.shape.completeness
export type SessionEvidenceCompleteness = z.infer<typeof SessionEvidenceCompletenessSchema>

export const SessionEvidenceStatusSchema = zSessionTurnEvidence.shape.status
export type SessionEvidenceStatus = z.infer<typeof SessionEvidenceStatusSchema>

export const SessionTurnEvidenceSchema = zSessionTurnEvidence
export type SessionTurnEvidence = z.infer<typeof SessionTurnEvidenceSchema>

export const OperatorSessionTurnSchema = zOperatorSessionTurn
export type OperatorSessionTurn = z.infer<typeof OperatorSessionTurnSchema>

export const OperatorSessionRecordSchema = zOperatorSession
export type OperatorSessionRecord = z.infer<typeof OperatorSessionRecordSchema>

export const OperatorSessionRecordDetailSchema = zOperatorSessionDetail
export type OperatorSessionRecordDetail = z.infer<typeof OperatorSessionRecordDetailSchema>

export const OperatorSessionRecordPageSchema = zCursorPageOperatorSession
export type OperatorSessionRecordPage = z.infer<typeof OperatorSessionRecordPageSchema>

export const PaginationMetaSchema = zPaginationMeta
export type PaginationMeta = z.infer<typeof PaginationMetaSchema>

export const OperatorSessionMeResponseSchema = zOperatorSessionMeResponse
export type OperatorSessionMeResponse = z.infer<typeof OperatorSessionMeResponseSchema>

export const OperatorSessionSchema = zOperatorSessionMeResponse
export type OperatorSession = z.infer<typeof OperatorSessionSchema>

export const OperatorSessionLoginResponseSchema = zOperatorSessionLoginResponse
export type OperatorSessionLoginResponse = z.infer<typeof OperatorSessionLoginResponseSchema>

export const OperatorSessionRefreshResponseSchema = zOperatorSessionRefreshResponse
export type OperatorSessionRefreshResponse = z.infer<typeof OperatorSessionRefreshResponseSchema>

export const OperatorSessionLogoutResponseSchema = zOperatorSessionLogoutResponse
export type OperatorSessionLogoutResponse = z.infer<typeof OperatorSessionLogoutResponseSchema>

export type UnavailableSection = OperatorTraceDetail["unavailable_sections"][number]

export function parseOperatorSession(value: unknown): OperatorSession {
  return OperatorSessionSchema.parse(value)
}

export function parsePlatformHealth(value: unknown): PlatformHealth {
  return PlatformHealthSchema.parse(value)
}

export const EvidenceRangeSchema = zOperatorEvidenceSummary.shape.range
export type EvidenceRange = z.infer<typeof EvidenceRangeSchema>

export const EvidenceCompletenessCountsSchema = zEvidenceCompletenessCounts
export type EvidenceCompletenessCounts = z.infer<typeof EvidenceCompletenessCountsSchema>

export const EvidenceStatusCountsSchema = zEvidenceStatusCounts
export type EvidenceStatusCounts = z.infer<typeof EvidenceStatusCountsSchema>

export const EvidenceDeliveryCountsSchema = zEvidenceDeliveryCounts
export type EvidenceDeliveryCounts = z.infer<typeof EvidenceDeliveryCountsSchema>

export const EvidenceCapturePolicySchema = zEvidenceCapturePolicy
export type EvidenceCapturePolicy = z.infer<typeof EvidenceCapturePolicySchema>

export const EvidenceLegalHoldSchema = zEvidenceLegalHold
export type EvidenceLegalHold = z.infer<typeof EvidenceLegalHoldSchema>

export const OperatorEvidenceSummarySchema = zOperatorEvidenceSummary
export type OperatorEvidenceSummary = z.infer<typeof OperatorEvidenceSummarySchema>

export const DirectiveInjectionModeSchema = zOperatorDirectiveSummary.shape.injection_mode
export type DirectiveInjectionMode = z.infer<typeof DirectiveInjectionModeSchema>

export const DirectiveUsageRangeSchema = zOperatorDirectiveDetail.shape.usage_range
export type DirectiveUsageRange = z.infer<typeof DirectiveUsageRangeSchema>

export const OperatorDirectiveSummarySchema = zOperatorDirectiveSummary
export type OperatorDirectiveSummary = z.infer<typeof OperatorDirectiveSummarySchema>

export const OperatorDirectiveVersionSchema = zOperatorDirectiveVersion
export type OperatorDirectiveVersion = z.infer<typeof OperatorDirectiveVersionSchema>

export const OperatorDirectiveUsageSchema = zOperatorDirectiveUsage
export type OperatorDirectiveUsage = z.infer<typeof OperatorDirectiveUsageSchema>

export const OperatorDirectiveDetailSchema = zOperatorDirectiveDetail
export type OperatorDirectiveDetail = z.infer<typeof OperatorDirectiveDetailSchema>

export const OperatorDirectivePageSchema = zOperatorDirectivePage
export type OperatorDirectivePage = z.infer<typeof OperatorDirectivePageSchema>

export const DeletionRangeSchema = zOperatorEvidenceDeletions.shape.range
export const DeletionStoreSchema = zStoreReceipt.shape.store
export const ReceiptStatusSchema = zStoreReceipt.shape.status
export const ErasureStatusSchema = zErasureJob.shape.status
export type DeletionStore = z.infer<typeof DeletionStoreSchema>
export type ReceiptStatus = z.infer<typeof ReceiptStatusSchema>
export type ErasureStatus = z.infer<typeof ErasureStatusSchema>

export const OperatorEvidenceDeletionsSchema = zOperatorEvidenceDeletions
export type OperatorEvidenceDeletions = z.infer<typeof OperatorEvidenceDeletionsSchema>

export const TimeseriesMetricSchema = zOperatorTimeseriesResponse.shape.metric
export const TimeseriesBucketSchema = zOperatorTimeseriesResponse.shape.bucket
export type TimeseriesMetric = z.infer<typeof TimeseriesMetricSchema>
export type TimeseriesBucket = z.infer<typeof TimeseriesBucketSchema>

export const OperatorTimeseriesPointSchema = zOperatorTimeseriesPoint
export type OperatorTimeseriesPoint = z.infer<typeof OperatorTimeseriesPointSchema>

export const OperatorTimeseriesSeriesSchema = zOperatorTimeseriesSeries
export type OperatorTimeseriesSeries = z.infer<typeof OperatorTimeseriesSeriesSchema>

export const OperatorTimeseriesSchema = zOperatorTimeseriesResponse
export type OperatorTimeseries = z.infer<typeof OperatorTimeseriesSchema>

export function parseOperatorTimeseries(value: unknown): OperatorTimeseries {
  return OperatorTimeseriesSchema.parse(value)
}
