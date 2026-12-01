<script setup lang="ts">
import { computed, ref } from "vue"
import { RefreshCw } from "@lucide/vue"
import type { PublicOperatorContext } from "~~/shared/operator/public"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import { formatLiveRelative } from "@/lib/live-format"
import { OVERVIEW_SOURCE_STATE_LABELS, type OverviewSourceRow } from "@/lib/overview-view"

/**
 * "What this page read" (board 11).
 *
 * The board draws one row per source: mono contract path, a state badge and the
 * read time, with `event stream · offline · n/a` as the last row. The session
 * facts sit behind the second tab, because who the read ran as is real data the
 * board states in the top bar rather than one row per field.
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

const { state, reconnect } = useOperatorEventStream(() => props.streamEnabled)

const STREAM_LABELS = {
  connecting: "Connecting",
  connected: "Connected",
  unavailable: "Offline",
} as const

const STREAM_TONE = {
  connecting: "warn",
  connected: "ok",
  unavailable: "neutral",
} as const

const streamState = computed(() => STREAM_LABELS[state.value])

function roleLabel(role: string | null): string {
  if (!role) return "Not reported"
  return role.charAt(0).toUpperCase() + role.slice(1)
}
</script>

<template>
  <IxPanel title="What this page read" sub="each source reports its own state" flush>
    <IxTabs
      v-model="tab"
      :tabs="[
        { value: 'contracts', label: 'Contracts', count: sources.length + 1 },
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
      <div class="flex items-center gap-3 border-b border-line-subtle px-4 py-2">
        <span class="min-w-0 flex-1 truncate font-mono text-xs text-fg-1">event stream</span>
        <IxBadge :tone="STREAM_TONE[state]">{{ streamState }}</IxBadge>
        <span class="w-20 shrink-0 text-right font-mono text-[0.6875rem] text-fg-3">n/a</span>
      </div>
    </div>

    <div v-else role="tabpanel" aria-label="Sources and session" class="flex flex-col gap-3 px-4 py-3">
      <dl class="flex flex-col">
        <div class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-1.5">
          <dt class="text-xs text-fg-3">Role</dt>
          <dd class="text-xs text-fg-1">{{ roleLabel(context?.role ?? null) }}</dd>
        </div>
        <div class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-1.5">
          <dt class="text-xs text-fg-3">Organization</dt>
          <dd class="min-w-0 truncate text-right text-xs text-fg-1" :title="context?.org_name">{{ context?.org_name ?? "Not reported" }}</dd>
        </div>
        <div class="flex items-baseline justify-between gap-3 border-b border-line-subtle py-1.5">
          <dt class="text-xs text-fg-3">Slug</dt>
          <dd class="font-mono text-xs text-fg-2">{{ context?.org_slug ?? "Not reported" }}</dd>
        </div>
        <div class="flex items-baseline justify-between gap-3 py-1.5">
          <dt class="text-xs text-fg-3">Verified</dt>
          <dd class="font-mono text-xs whitespace-nowrap text-fg-2">
            {{ formatGovernStamp(context?.observed_at ?? null) }}
          </dd>
        </div>
      </dl>

      <div class="flex items-center justify-between gap-2 border-t border-line-subtle pt-3" :data-stream-state="state">
        <span class="flex items-center gap-2 text-xs text-fg-2">
          <span class="size-[7px] rounded-full" :class="state === 'connected' ? 'bg-ok' : 'bg-fg-off'" aria-hidden="true" />
          Event stream · {{ streamState }}
        </span>
        <button type="button" class="ix-button-secondary h-7 px-2 text-xs" @click="reconnect">
          <RefreshCw :size="12" :stroke-width="1.8" aria-hidden="true" />
          Reconnect
        </button>
      </div>
    </div>
  </IxPanel>
</template>
