<script setup lang="ts">
import type { Component } from "vue"

/**
 * `IxChip`: a control-height-adjacent label (board 02 `.chip`).
 *
 * Used for entity chips (`session 7c3f9e21`), the filter count chips and the
 * top-bar content/time controls. `mono` switches the identifier voice.
 * `as="button"` makes it operable; a chip with behaviour must be a button.
 */
withDefaults(
  defineProps<{
    mono?: boolean
    dashed?: boolean
    active?: boolean
    as?: "span" | "button"
    icon?: Component
    /** Accessible name for an icon-only chip; ignored when there is a slot. */
    label?: string
  }>(),
  { mono: false, dashed: false, active: false, as: "span", icon: undefined, label: undefined },
)
</script>

<template>
  <component
    :is="as"
    :type="as === 'button' ? 'button' : undefined"
    :aria-label="as === 'button' ? label : undefined"
    :aria-pressed="as === 'button' && active !== undefined ? active : undefined"
    class="ix-chip"
    :class="{ 'ix-chip-mono': mono, 'ix-chip-active': active }"
    :data-dashed="dashed ? 'true' : undefined"
  >
    <component :is="icon" v-if="icon" :size="13" :stroke-width="1.75" aria-hidden="true" />
    <slot />
  </component>
</template>

<style scoped>
.ix-chip {
  display: inline-flex;
  height: 1.5rem;
  align-items: center;
  gap: 0.375rem;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  padding: 0 0.5625rem;
  background: var(--ix-raised);
  font-family: var(--font-sans);
  font-size: 0.78125rem;
  line-height: 1;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

.ix-chip[data-dashed="true"] {
  border-style: dashed;
  border-color: var(--ix-line-strong);
  background: transparent;
  color: var(--ix-fg-3);
}

.ix-chip-mono {
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
}

.ix-chip-active {
  border-color: var(--ix-accent);
  background: var(--ix-accent-tint);
  color: var(--ix-fg-1);
}

button.ix-chip {
  transition: border-color 120ms ease, background-color 120ms ease, color 120ms ease;
}

button.ix-chip:hover {
  border-color: var(--ix-line-strong);
  color: var(--ix-fg-1);
}

button.ix-chip:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}
</style>
