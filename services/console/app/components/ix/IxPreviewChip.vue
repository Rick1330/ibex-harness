<script setup lang="ts">
/**
 * `IxPreviewChip`: "Preview · fixtures" (board 41, spec §6).
 *
 * The Platform-tier honesty marker: it says the surface renders labelled
 * fixtures, so nothing on the page can be read as live. Rendered from
 * `useSurfaceData`'s `fixture` status, never hard-coded per page.
 */
withDefaults(
  defineProps<{
    /** Overrides the default marker; must still say fixtures. */
    label?: string
  }>(),
  { label: "Preview · fixtures" },
)
</script>

<template>
  <IxChip mono dashed>{{ label }}</IxChip>
</template>
