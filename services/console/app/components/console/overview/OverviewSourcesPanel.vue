<script setup lang="ts">
import { ref } from "vue"
import type { PublicOperatorContext } from "~~/shared/operator/public"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import OverviewStreamPanel from "./OverviewStreamPanel.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import { formatLiveRelative } from "@/lib/live-format"
import { OVERVIEW_SOURCE_STATE_LABELS, type OverviewSourceRow } from "@/lib/overview-view"

/**
 * "What this page read" (board 11).
 *
 * Each read reports its own state and its own observation time, so a page that is
 * half-read cannot look whole. The second tab is the session and stream detail
 * the operating model needs: who the read ran as, and whether the event stream —
 * a liveness indicator only — is open.
 */
const props = defineProps<{
  sources: OverviewSourceRow[]
  context: PublicOperatorContext | null
  nowMs: number | null
  streamEnabled: boolean
}>()

const TONE = {
  ok: "ok",
  degraded: "warn",
  missing: "crit",
  pending: "neutral",
} as const

const tab = ref("contracts")

function roleLabel(role: string | null): string {
  if (!role) return "Not reported by the session"
  return role.charAt(0).toUpperCase() + role.slice(1)
}
</script>

<template>
  <IxPanel title="What this page read" sub="each source reports its own state" flush>
    <IxTabs
      v-model="tab"
      :tabs="[
        { value: 'contracts', label: 'Contracts', count: sources.length },
        { value: 'session', label: 'Sources and session' },
      ]"
      label="What this page read"
    />

    <div v-if="tab === 'contracts'" role="tabpanel" aria-label="Read contracts" class="flex flex-col">
      <div v-for="source in sources" :key="source.id" class="flex items-center gap-3 border-b border-line-subtle px-4 py-2">
        <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1" :title="source.contract">{{ source.contract }}</span>
        <IxBadge :tone="TONE[source.state]">{{ OVERVIEW_SOURCE_STATE_LABELS[source.state] }}</IxBadge>
        <span class="w-20 shrink-0 text-right font-mono text-[0.6875rem] text-fg-3">
          {{ source.observedAt ? formatLiveRelative(source.observedAt, props.nowMs) : "n/a" }}
        </span>
      </div>
      <div class="flex flex-col gap-2 px-4 py-3">
        <IxNotExposed
          label="Evidence coverage"
          reason="health is not certification, so coverage is left unreported"
          source="operator.evidence.summary.v1"
        />
        <p class="text-[0.6875rem] leading-4 text-fg-3">
          A source that did not resolve keeps its own row. Nothing on this page is carried over from an earlier read.
        </p>
      </div>
    </div>

    <div v-else role="tabpanel" aria-label="Sources and session" class="flex flex-col gap-3 px-4 py-3">
      <div class="grid gap-3 lg:grid-cols-2">
        <div class="rounded-lg border border-line-subtle bg-surface px-3.5 py-3">
          <h3 class="text-xs font-medium text-fg-1">This session</h3>
          <dl class="mt-2 space-y-2 text-xs">
            <div class="flex items-baseline justify-between gap-3">
              <dt class="text-fg-3">Role</dt>
              <dd class="text-fg-1">{{ roleLabel(context?.role ?? null) }}</dd>
            </div>
            <div class="flex items-baseline justify-between gap-3">
              <dt class="text-fg-3">Organization</dt>
              <dd class="min-w-0 truncate text-right text-fg-1" :title="context?.org_name">{{ context?.org_name ?? "Not reported" }}</dd>
            </div>
            <div class="flex items-baseline justify-between gap-3">
              <dt class="text-fg-3">Slug</dt>
              <dd class="font-mono text-[0.6875rem] text-fg-2">{{ context?.org_slug ?? "Not reported" }}</dd>
            </div>
            <div class="flex items-baseline justify-between gap-3">
              <dt class="text-fg-3">Session verified</dt>
              <dd class="font-mono text-[0.6875rem] whitespace-nowrap text-fg-2">
                {{ formatGovernStamp(context?.observed_at ?? null) }}
              </dd>
            </div>
            <div class="flex items-baseline justify-between gap-3">
              <dt class="text-fg-3">Mode</dt>
              <dd class="text-fg-1">Read-only</dd>
            </div>
          </dl>
        </div>

        <OverviewStreamPanel :enabled="props.streamEnabled" :now-ms="props.nowMs" />
      </div>
    </div>
  </IxPanel>
</template>
