<script setup lang="ts">
/**
 * `IxDot`: the 7px state dot (board 02 `.dot`).
 *
 * A dot alone is not an accessible signal, so it takes a `label` when it stands
 * for state on its own (it then renders `role="img"`); a dot rendered beside its
 * own text stays decorative and hidden from the accessibility tree.
 * `pulse` adds the live-tail ring and is removed under `prefers-reduced-motion`.
 */
export type IxDotTone = "neutral" | "ok" | "warn" | "crit" | "info" | "memory"

withDefaults(
  defineProps<{
    tone?: IxDotTone
    pulse?: boolean
    label?: string
  }>(),
  { tone: "neutral", pulse: false, label: undefined },
)
</script>

<template>
  <span
    class="ix-dot"
    :data-tone="tone"
    :data-pulse="pulse ? 'true' : undefined"
    :role="label ? 'img' : undefined"
    :aria-label="label"
    :aria-hidden="label ? undefined : 'true'"
  />
</template>

<style scoped>
.ix-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 9999px;
  background: var(--ix-fg-off);
}

.ix-dot[data-tone="ok"] {
  background: var(--ix-ok);
}

.ix-dot[data-tone="warn"] {
  background: var(--ix-warn);
}

.ix-dot[data-tone="crit"] {
  background: var(--ix-crit);
}

.ix-dot[data-tone="info"] {
  background: var(--ix-info);
}

.ix-dot[data-tone="memory"] {
  background: var(--ix-memory);
}

.ix-dot[data-pulse="true"] {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ix-ok) 22%, transparent);
}

@media (prefers-reduced-motion: no-preference) {
  .ix-dot[data-pulse="true"] {
    animation: ix-dot-pulse 2.4s ease-in-out infinite;
  }
}

@keyframes ix-dot-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--ix-ok) 22%, transparent);
  }

  50% {
    box-shadow: 0 0 0 5px color-mix(in srgb, var(--ix-ok) 8%, transparent);
  }
}
</style>
