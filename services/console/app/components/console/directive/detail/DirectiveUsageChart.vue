<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { usageRows } from "@/lib/directive-detail"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * "Sessions served by each version" (board 32, middle column).
 *
 * The contract serves per-version session counts for the window and no
 * timeseries, so each version is one proportional bar with its exact count. The
 * bars are labelled by version, so the legend the board draws is redundant here
 * and the count is never inferred from a length.
 */
const props = defineProps<{ detail: PublicOperatorDirectiveDetail }>()

const rows = computed(() => usageRows(props.detail))
const peak = computed(() => Math.max(1, ...rows.value.map((row) => row.sessions)))

function width(row: { sessions: number }): string {
  return `${Math.max(2, (row.sessions / peak.value) * 100)}%`
}
</script>

<template>
  <IxPanel title="Sessions served by each version">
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
  </IxPanel>
</template>
