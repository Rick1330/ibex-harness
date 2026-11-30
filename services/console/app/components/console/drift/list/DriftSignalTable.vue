<script setup lang="ts">
import { UserRound } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import { formatGovernRelative, GOVERN_NOW } from "@/lib/govern-format"
import { driftChange, driftSuspectedCauses, formatDriftValue, type DriftSignal } from "@/lib/drift-preview"

/**
 * The drift-signal inbox under the board-42 comparison.
 *
 * Selection lives in the URL (`incident`-style `signal` field is not part of the
 * codec; the page keeps the selected id in state and the peek panel reads it), so
 * this table only reports the row the reader clicks. Severity and state are words;
 * the owner column says "No owner" in words plus an icon, not colour alone.
 */
withDefaults(defineProps<{ rows: DriftSignal[]; selectedId: string | null; loading?: boolean }>(), {
  loading: false,
})
const emit = defineEmits<{ select: [id: string] }>()

function causeLabel(signal: DriftSignal): string {
  const causes = driftSuspectedCauses(signal)
  return causes.length === 0 ? "No recorded change" : causes[0]!.cause.title
}
</script>

<template>
  <div class="ix-scroll min-w-0 overflow-x-auto" role="region" aria-label="Scrollable table" tabindex="0">
    <table class="w-full min-w-[58rem] border-collapse text-[0.84375rem]" aria-label="Drift signals">
      <caption class="sr-only">
        Drift signals with the observed change, severity, opening time, suspected cause, owner and state.
      </caption>
      <thead>
        <tr class="border-b border-line">
          <th scope="col" class="h-8 px-3 text-left text-xs font-medium text-fg-3">Signal</th>
          <th scope="col" class="h-8 w-[6.5rem] px-3 text-left text-xs font-medium text-fg-3">Change</th>
          <th scope="col" class="h-8 w-[6.5rem] px-3 text-left text-xs font-medium text-fg-3">Severity</th>
          <th scope="col" class="h-8 w-[6rem] px-3 text-left text-xs font-medium text-fg-3">Opened</th>
          <th scope="col" class="h-8 px-3 text-left text-xs font-medium text-fg-3">Suspected cause</th>
          <th scope="col" class="h-8 w-[8rem] px-3 text-left text-xs font-medium text-fg-3">Owner</th>
          <th scope="col" class="h-8 w-[7.5rem] px-3 text-left text-xs font-medium text-fg-3">State</th>
        </tr>
      </thead>
      <tbody>
        <template v-if="loading">
          <tr v-for="index in 5" :key="`skeleton-${index}`" aria-hidden="true" class="border-b border-line-subtle">
            <td colspan="7" class="px-3 py-3">
              <span class="block h-3 w-1/3 animate-pulse rounded bg-raised" />
              <span class="mt-1.5 block h-2.5 w-1/5 animate-pulse rounded bg-raised" />
            </td>
          </tr>
        </template>
        <tr
          v-for="signal in loading ? [] : rows"
          :key="signal.id"
          :aria-label="`Select ${signal.metric}`"
          :data-selected="selectedId === signal.id ? 'true' : undefined"
          class="cursor-pointer border-b border-line-subtle transition-colors last:border-b-0 hover:bg-raised/40 data-[selected=true]:bg-raised"
          @click="emit('select', signal.id)"
        >
          <td class="px-3 py-2">
            <span class="block text-[0.8125rem] font-medium text-fg-1">{{ signal.metric }}</span>
            <span class="mt-0.5 block truncate text-[0.625rem] text-fg-3">
              {{ signal.agent.name }} · {{ signal.agent.version }}
            </span>
          </td>
          <td class="px-3 py-2">
            <span class="block font-mono text-xs font-medium text-fg-1 tabular-nums">{{ driftChange(signal).label }}</span>
            <span class="mt-0.5 block text-[0.625rem] text-fg-3">{{ formatDriftValue(signal.observed, signal.unit) }}</span>
          </td>
          <td class="px-3 py-2">
            <IxBadge :tone="signal.severity === 'critical' ? 'crit' : signal.severity === 'warning' ? 'warn' : 'neutral'">
              {{ signal.severity }}
            </IxBadge>
          </td>
          <td class="px-3 py-2">
            <span class="text-xs whitespace-nowrap text-fg-2">{{ formatGovernRelative(signal.openedAt, GOVERN_NOW) }}</span>
          </td>
          <td class="px-3 py-2">
            <span class="block max-w-[18rem] truncate text-xs text-fg-2">{{ causeLabel(signal) }}</span>
          </td>
          <td class="px-3 py-2">
            <span v-if="signal.owner" class="text-xs text-fg-2">{{ signal.owner }}</span>
            <span v-else class="inline-flex items-center gap-1 text-xs text-warn">
              <UserRound :size="11" :stroke-width="2" aria-hidden="true" />
              No owner
            </span>
          </td>
          <td class="px-3 py-2">
            <IxBadge
              :tone="signal.state === 'open' ? 'crit' : signal.state === 'acknowledged' ? 'warn' : signal.state === 'resolved' ? 'ok' : 'neutral'"
            >
              {{ signal.state }}
            </IxBadge>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
