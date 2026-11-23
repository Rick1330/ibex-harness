<script setup lang="ts">
/**
 * `IxKpiRow`: the bordered figure strip (board 02 `.kpis`).
 *
 * A `<dl>` so assistive technology reads label/value pairs; each `IxKpi` is one
 * term/definition group. `wrap` allows the row to stack on narrow viewports
 * instead of overflowing.
 */
withDefaults(
  defineProps<{
    /** Accessible name for the strip, e.g. "Session counts". */
    label?: string
    wrap?: boolean
  }>(),
  { label: "Key figures", wrap: false },
)
</script>

<template>
  <dl class="ix-kpi-row" :data-wrap="wrap ? 'true' : undefined" :aria-label="label">
    <slot />
  </dl>
</template>

<style scoped>
.ix-kpi-row {
  display: flex;
  flex: none;
  margin: 0;
  border: 1px solid var(--ix-line);
  border-radius: 10px;
  background: var(--ix-surface);
  overflow: hidden;
}

.ix-kpi-row[data-wrap="true"] {
  flex-wrap: wrap;
}

@media (max-width: 767px) {
  .ix-kpi-row {
    flex-wrap: wrap;
  }
}
</style>
