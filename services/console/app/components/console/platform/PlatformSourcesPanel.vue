<script setup lang="ts">
import { BookOpenCheck } from "@lucide/vue"
import type { PublicOperatorContext, PublicPlatformHealth } from "~~/shared/operator/public"
import IxBadge, { type IxBadgeTone } from "@/components/ix/IxBadge.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { SessionReadFailure } from "@/lib/session-read"
import { formatGovernStamp } from "@/lib/govern-format"
import { formatLiveRelative, type LiveStaleness } from "@/lib/live-format"
import { PLATFORM_CONTRACT } from "@/lib/platform-view"
import { PLATFORM_STALE_AFTER_SECONDS } from "@/lib/platform-readiness"

/**
 * "What this page read" (board 38, mirroring board 11's panel).
 *
 * One contract, one snapshot, one session. The panel exists so the page cannot
 * look whole when it is not: each read reports its own state and its own
 * observation time, a failed snapshot keeps its row, and the freshness bound is
 * written down instead of implied.
 */
const props = defineProps<{
  health: PublicPlatformHealth | null
  context: PublicOperatorContext | null
  staleness: LiveStaleness
  failure: SessionReadFailure | null
  loading: boolean
  authIssue: boolean
  nowMs: number | null
}>()

const CONTEXT_CONTRACT = "operator.context.read.v1"
const STALE_AFTER_MINUTES = PLATFORM_STALE_AFTER_SECONDS / 60

type ReadState = "live" | "partial" | "unavailable" | "pending"

function state(): ReadState {
  if (props.loading) return "pending"
  if (!props.health) return "unavailable"
  return props.staleness.stale ? "partial" : "live"
}

function label(value: ReadState): string {
  if (value === "live") return "Live"
  if (value === "partial") return "Partial"
  if (value === "pending") return "Reading"
  return "Unavailable"
}

const TONE: Record<ReadState, IxBadgeTone> = {
  live: "ok",
  partial: "warn",
  unavailable: "crit",
  pending: "neutral",
}

function roleLabel(role: string | null): string {
  if (!role) return "Not reported by the session"
  return role.charAt(0).toUpperCase() + role.slice(1)
}
</script>

<template>
  <IxPanel title="What this page read" sub="one contract, one snapshot">
    <template #icon>
      <BookOpenCheck :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
    </template>

    <div class="flex flex-col">
      <div class="flex items-center gap-3 border-b border-line-subtle py-2">
        <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1" :title="PLATFORM_CONTRACT">{{ PLATFORM_CONTRACT }}</span>
        <IxBadge :tone="TONE[state()]">{{ label(state()) }}</IxBadge>
        <span class="w-20 shrink-0 text-right font-mono text-[0.6875rem] text-fg-3">
          {{ props.health?.observed_at ? formatLiveRelative(props.health.observed_at, props.nowMs) : "n/a" }}
        </span>
      </div>
      <div class="flex items-center gap-3 border-b border-line-subtle py-2">
        <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1" :title="CONTEXT_CONTRACT">{{ CONTEXT_CONTRACT }}</span>
        <IxBadge :tone="props.context ? 'ok' : 'neutral'">{{ props.context ? "Live" : "Not read" }}</IxBadge>
        <span class="w-20 shrink-0 text-right font-mono text-[0.6875rem] text-fg-3">
          {{ props.context?.observed_at ? formatLiveRelative(props.context.observed_at, props.nowMs) : "n/a" }}
        </span>
      </div>
    </div>

    <p
      v-if="props.authIssue"
      class="mt-3 rounded-lg border border-crit/30 bg-crit-tint/40 px-3 py-2 text-[0.6875rem] leading-4 text-fg-2"
    >
      The operator API refused this read. The console does not retry with a fixture: the snapshot row stays
      unavailable until a session that can read it is presented.
    </p>

    <p
      v-else-if="props.failure"
      class="mt-3 rounded-lg border border-warn/30 bg-warn-tint/40 px-3 py-2 text-[0.6875rem] leading-4 text-fg-2"
    >
      Read failed{{ props.failure.status ? ` with ${props.failure.status}` : "" }} ·
      {{ props.failure.requestId ?? "no request id returned" }}. Nothing is carried over from an earlier visit.
    </p>

    <p
      v-else-if="props.staleness.stale"
      class="mt-3 rounded-lg border border-warn/30 bg-warn-tint/40 px-3 py-2 text-[0.6875rem] leading-4 text-fg-2"
    >
      <span class="font-medium">Data ends at {{ formatGovernStamp(props.health?.observed_at ?? null) }}.</span>
      The snapshot is {{ props.staleness.asSpan }} and is past the {{ STALE_AFTER_MINUTES }}-minute freshness bound;
      nothing newer was read, so no figure on this page describes the present.
    </p>

    <dl class="mt-3 grid gap-x-6 gap-y-1.5 border-t border-line-subtle pt-3 text-xs sm:grid-cols-2">
      <div class="flex items-baseline justify-between gap-3">
        <dt class="text-fg-3">Role</dt>
        <dd class="text-fg-1">{{ roleLabel(props.context?.role ?? null) }}</dd>
      </div>
      <div class="flex items-baseline justify-between gap-3">
        <dt class="text-fg-3">Organization</dt>
        <dd class="min-w-0 truncate text-right text-fg-1" :title="props.context?.org_name">{{ props.context?.org_name ?? "Not reported" }}</dd>
      </div>
      <div class="flex items-baseline justify-between gap-3">
        <dt class="text-fg-3">Slug</dt>
        <dd class="font-mono text-[0.6875rem] text-fg-2">{{ props.context?.org_slug ?? "Not reported" }}</dd>
      </div>
      <div class="flex items-baseline justify-between gap-3">
        <dt class="text-fg-3">Snapshot observed</dt>
        <dd class="font-mono text-[0.6875rem] whitespace-nowrap text-fg-2">
          {{ formatGovernStamp(props.health?.observed_at ?? null) }}
        </dd>
      </div>
      <div class="flex items-baseline justify-between gap-3">
        <dt class="text-fg-3">Freshness bound</dt>
        <dd class="text-fg-1">{{ STALE_AFTER_MINUTES }} minutes</dd>
      </div>
      <div class="flex items-baseline justify-between gap-3">
        <dt class="text-fg-3">Mode</dt>
        <dd class="text-fg-1">Read-only</dd>
      </div>
    </dl>
  </IxPanel>
</template>
