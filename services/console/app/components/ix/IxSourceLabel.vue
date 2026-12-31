<script setup lang="ts">
/**
 * `IxSourceLabel`: the mono provenance label (board 02 `.src`, spec §1).
 *
 * Every number in the v2 design carries where it came from. The label is
 * text — not a tooltip — so it survives copy-paste and screen readers.
 */
withDefaults(
  defineProps<{
    /** Contract path or read identifier. Rendered verbatim. */
    source: string
    /** Optional prefix, default `src`. */
    prefix?: string
    title?: string
  }>(),
  { prefix: "src", title: undefined },
)
</script>

<template>
  <span class="ix-source" :title="title ?? source">
    <span class="ix-source-prefix">{{ prefix }}</span>
    <span class="ix-source-path">{{ source }}</span>
  </span>
</template>

<style scoped>
.ix-source {
  display: inline-flex;
  min-width: 0;
  max-width: 100%;
  align-items: baseline;
  gap: 0.3125rem;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-3);
}

.ix-source-prefix {
  letter-spacing: 0.06em;
  text-transform: uppercase;
  font-size: 0.6875rem;
}

.ix-source-path {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
