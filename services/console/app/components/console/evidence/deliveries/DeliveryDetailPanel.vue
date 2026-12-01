<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { formatGovernClock } from "@/lib/govern-format"
import { PROPOSED_DELIVERIES_CONTRACT } from "@/lib/evidence-content"
import { formatBackoff, type DeliveryRow } from "@/lib/evidence-deliveries"

/**
 * Board 35's delivery detail.
 *
 * The row is a proposed contract, so the panel carries the marker and names the
 * contract. The attempt history is the record's own; the retry schedule is the
 * policy the proposed contract declares. The two links the board draws (open
 * session, open run) need a delivery→run join no contract carries, so they are
 * one explicit not-exposed row instead of two dead links.
 */
const props = defineProps<{ row: DeliveryRow | null }>()

const badgeTone = computed(() =>
  props.row ? (props.row.tone === "ok" ? "ok" : props.row.tone === "crit" ? "crit" : props.row.tone === "warn" ? "warn" : "neutral") : "neutral",
)

const rows = computed(() => {
  const row = props.row
  if (!row) return []
  const items = [
    { label: "Agent", value: row.agent, mono: true },
    { label: "Destination", value: row.destination, mono: true },
    { label: "Outbox row", value: row.outboxId, mono: true },
    { label: "Payload", value: row.payloadBytes === null ? "not recorded" : `${(row.payloadBytes / 1024).toFixed(1)} KB`, mono: true },
  ]
  if (row.nextAttemptAt) items.push({ label: "Next attempt", value: formatGovernClock(row.nextAttemptAt), mono: true })
  if (row.backoffSeconds !== null) items.push({ label: "Backoff", value: formatBackoff(row.backoffSeconds) ?? "not scheduled", mono: true })
  return items
})
</script>

<template>
  <aside class="min-w-0" aria-label="Delivery detail">
    <template v-if="row">
      <div class="mb-2 flex flex-wrap items-center gap-2">
        <IxBadge :tone="badgeTone">{{ row.stateLabel }}</IxBadge>
        <span class="font-mono text-sm text-fg-1">{{ row.runId }}</span>
      </div>

      <p class="mb-3 text-base font-semibold text-fg-1">{{ row.lastError ?? "No error recorded" }}</p>

      <IxKv :items="rows" label="Delivery record" />
      <IxSourceLabel :source="PROPOSED_DELIVERIES_CONTRACT" class="mt-2" />

      <div class="mt-4">
        <p class="mb-1 text-xs font-medium text-fg-2">Attempts</p>
        <ol v-if="row.attempts.length" class="flex flex-col">
          <li
            v-for="(attempt, index) in row.attempts"
            :key="`${attempt.at}-${index}`"
            class="flex items-center gap-3 border-t border-line-subtle py-2"
          >
            <span class="w-14 shrink-0 font-mono text-xs text-fg-3">try {{ index + 1 }}</span>
            <span class="min-w-0 flex-1 text-xs text-fg-2">{{ attempt.result }}</span>
            <span class="shrink-0 font-mono text-xs text-fg-3">{{ formatGovernClock(attempt.at) }}</span>
          </li>
        </ol>
        <p v-else class="text-xs text-fg-3">No attempt recorded.</p>
      </div>

      <div class="mt-4">
        <IxNotExposed label="Run and session links" reason="not exposed" :source="PROPOSED_DELIVERIES_CONTRACT" />
      </div>
    </template>
    <p v-else class="py-6 text-sm text-fg-3">Select a row to read its attempt history.</p>
  </aside>
</template>
