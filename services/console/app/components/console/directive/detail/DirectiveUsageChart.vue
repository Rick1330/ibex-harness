<script setup lang="ts">
import { computed } from "vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { usageRows } from "@/lib/directive-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * "Sessions served by each version" (board 32, middle column).
 *
 * The board draws a two-version line chart over time. The contract serves the
 * per-version session counts for the window and no timeseries, so the panel
 * renders the served comparison as proportional bars and names the missing
 * series with the contract it would need — it does not plot a session series
 * (which is a different surface) under a directive heading.
 */
const props = defineProps<{ detail: PublicOperatorDirectiveDetail }>()

const rows = computed(() => usageRows(props.detail))
const peak = computed(() => Math.max(1, ...rows.value.map((row) => row.sessions)))
const total = computed(() => props.detail.usage_total_sessions)

function width(row: { sessions: number }): string {
  return `${Math.max(2, (row.sessions / peak.value) * 100)}%`
}
</script>

<template>
  <IxPanel title="Sessions served by each version" :sub="`${formatGovernNumber(total)} sessions · ${detail.usage_range}`">
    <div class="flex flex-col gap-2">
      <div v-for="row in rows" :key="row.key" class="flex flex-col gap-1">
        <div class="flex items-center gap-2 text-xs">
          <span class="w-9 shrink-0 font-mono text-fg-1">{{ row.versionLabel }}</span>
          <span class="flex h-2 min-w-0 flex-1 overflow-hidden rounded-sm bg-raised" aria-hidden="true">
            <span
              class="block h-full rounded-sm"
              :class="row.isCurrent ? 'bg-accent' : 'bg-fg-off'"
              :style="{ width: width(row) }"
            />
          </span>
          <span class="shrink-0 font-mono tabular-nums text-fg-2">{{ row.sessionsLabel }}</span>
          <span class="w-14 shrink-0 text-right font-mono text-[0.6875rem] text-fg-3">{{ row.shareLabel }}</span>
        </div>
      </div>
      <p v-if="rows.length === 0" class="text-xs text-fg-3">No session in this window resolved to a version of this directive.</p>
    </div>

    <div class="mt-3 flex flex-col gap-2 border-t border-line-subtle pt-3">
      <IxNotExposed
        label="Sessions over time"
        reason="the contract serves per-version totals for the window, not a timeseries"
        source="operator.directives.usage-series"
      />
      <p v-if="detail.usage_truncated" class="text-[0.6875rem] leading-4 text-fg-3">
        The table lists the busiest versions; the session total above is exact.
      </p>
      <IxSourceLabel source="operator.directives.get.v1 · usage" />
    </div>
  </IxPanel>
</template>
