<script setup lang="ts">
/**
 * `IxBadge`: the v2 status label (board 02 `.badge`).
 *
 * Always renders text, never a bare colour: colour is never the only signal.
 * Tones are tinted fills, except `neutral` (raised) and `dashed` (the
 * "not served / preview" marker).
 */
export type IxBadgeTone = "neutral" | "ok" | "warn" | "crit" | "info" | "memory"

withDefaults(
  defineProps<{
    tone?: IxBadgeTone
    dashed?: boolean
    /** Optional trailing detail, set in mono (a count, a reason, a duration). */
    detail?: string
  }>(),
  { tone: "neutral", dashed: false, detail: undefined },
)
</script>

<template>
  <span class="ix-badge" :data-tone="tone" :data-dashed="dashed ? 'true' : undefined">
    <slot />
    <span v-if="detail" class="ix-badge-detail">{{ detail }}</span>
  </span>
</template>

<style scoped>
.ix-badge {
  display: inline-flex;
  height: 1.375rem;
  align-items: center;
  gap: 0.375rem;
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 0 0.5rem;
  font-family: var(--font-sans);
  font-size: 0.75rem;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
}

.ix-badge[data-tone="neutral"] {
  background: var(--ix-raised);
  color: var(--ix-fg-2);
}

.ix-badge[data-tone="ok"] {
  background: var(--ix-ok-tint);
  color: var(--ix-ok-ink);
}

.ix-badge[data-tone="warn"] {
  background: var(--ix-warn-tint);
  color: var(--ix-warn-ink);
}

.ix-badge[data-tone="crit"] {
  background: var(--ix-crit-tint);
  color: var(--ix-crit-ink);
}

.ix-badge[data-tone="info"] {
  background: var(--ix-info-tint);
  color: var(--ix-info-ink);
}

.ix-badge[data-tone="memory"] {
  background: var(--ix-memory-tint);
  color: var(--ix-memory-ink);
}

.ix-badge[data-dashed="true"] {
  border: 1px dashed var(--ix-line-strong);
  background: transparent;
  color: var(--ix-fg-3);
}

.ix-badge-detail {
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  font-variant-numeric: tabular-nums;
  opacity: 0.85;
}
</style>
