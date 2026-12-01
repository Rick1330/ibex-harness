<script setup lang="ts">
/**
 * Row-shaped skeleton (board 05: "skeletons match the real layout").
 *
 * A list is replaced by the number of rows it will have, at the row height the
 * table uses, so the page does not jump when the read settles. It is not a
 * spinner, and it carries an accessible status name.
 */
withDefaults(defineProps<{ rows?: number; label?: string; height?: string }>(), {
  rows: 4,
  label: "Reading",
  height: "2.25rem",
})
</script>

<template>
  <div role="status" class="flex flex-col gap-2 py-1" :aria-label="label">
    <div
      v-for="index in rows"
      :key="index"
      class="ix-skeleton rounded"
      :style="{ height, width: `${92 - (index % 3) * 9}%` }"
    />
    <span class="sr-only">{{ label }}</span>
  </div>
</template>

<style scoped>
.ix-skeleton {
  background: var(--ix-raised);
  animation: ix-skeleton-pulse 1.6s ease-in-out infinite;
}

@keyframes ix-skeleton-pulse {
  50% {
    opacity: 0.55;
  }
}

@media (prefers-reduced-motion: reduce) {
  .ix-skeleton {
    animation: none;
  }
}
</style>
