<script setup lang="ts">
import { CircleDashed } from "@lucide/vue"

/**
 * `IxNotExposed`: the dashed "not exposed" row (board 02 `.una`, spec §6).
 *
 * This is the only honest rendering for a field the served contract does not
 * carry: the field name, the reason, and the mono contract path it would need.
 * It never renders a placeholder value.
 */
withDefaults(
  defineProps<{
    /** The field the design shows but the contract does not expose. */
    label: string
    reason?: string
    /** Contract path, e.g. `operator.sessions.messages`. */
    source: string
  }>(),
  { reason: "not exposed" },
)
</script>

<template>
  <div class="ix-not-exposed" role="note" :aria-label="`${label}: ${reason}. Needs ${source}.`">
    <CircleDashed class="ix-not-exposed-icon" :size="15" :stroke-width="1.75" aria-hidden="true" />
    <span class="ix-not-exposed-label">{{ label }}</span>
    <span class="ix-not-exposed-reason">{{ reason }}</span>
    <span class="ix-not-exposed-source">{{ source }}</span>
  </div>
</template>

<style scoped>
.ix-not-exposed {
  display: flex;
  min-width: 0;
  min-height: 2.125rem;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.625rem;
  border: 1px dashed var(--ix-line-strong);
  border-radius: 8px;
  padding: 0.25rem 0.75rem;
  font-size: 0.8125rem;
  color: var(--ix-fg-3);
}

.ix-not-exposed-icon {
  flex: none;
  color: var(--ix-fg-3);
}

.ix-not-exposed-label {
  font-weight: 500;
  color: var(--ix-fg-2);
}

.ix-not-exposed-reason {
  min-width: 0;
}

.ix-not-exposed-source {
  min-width: 0;
  max-width: 100%;
  margin-left: auto;
  overflow: hidden;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ix-fg-3);
}
</style>
