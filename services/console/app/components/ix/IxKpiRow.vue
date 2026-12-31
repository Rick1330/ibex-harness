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
  display: grid;
  flex: none;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 10.5rem), 1fr));
  gap: 0.75rem;
  margin: 0;
}

.ix-kpi-row[data-wrap="true"] {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
}

@media (max-width: 767px) {
  .ix-kpi-row {
    gap: 0.5rem;
  }
}
</style>
