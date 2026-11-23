<script setup lang="ts">
/**
 * `IxSavedViews`: the saved-view chip row (board 14, spec §7).
 *
 * Saved views are named filters with a time range. Selecting one is a read; the
 * console has no write path, so there is deliberately no "Save view" control
 * here — a page that ever gains one must add a served contract first.
 */
export type IxSavedView = {
  id: string
  label: string
  active?: boolean
}

withDefaults(
  defineProps<{
    views: IxSavedView[]
    label?: string
    /** Accessible name for the group of chips. */
    groupLabel?: string
  }>(),
  { label: "Saved views", groupLabel: "Saved views" },
)

const emit = defineEmits<{ select: [id: string] }>()
</script>

<template>
  <div class="ix-saved-views" role="group" :aria-label="groupLabel">
    <button
      v-for="view in views"
      :key="view.id"
      type="button"
      class="ix-saved-view"
      :data-active="view.active ? 'true' : undefined"
      :aria-pressed="Boolean(view.active)"
      @click="emit('select', view.id)"
    >
      {{ view.label }}
    </button>
    <span class="ix-saved-views-label">{{ label }}</span>
    <slot />
  </div>
</template>

<style scoped>
.ix-saved-views {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}

.ix-saved-view {
  display: inline-flex;
  height: 1.5rem;
  align-items: center;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  padding: 0 0.5625rem;
  background: var(--ix-raised);
  font-size: 0.78125rem;
  color: var(--ix-fg-2);
  transition: border-color 120ms ease, color 120ms ease, background-color 120ms ease;
}

.ix-saved-view:hover {
  border-color: var(--ix-line-strong);
  color: var(--ix-fg-1);
}

.ix-saved-view[data-active="true"] {
  border-color: var(--ix-accent);
  background: var(--ix-accent-tint);
  color: var(--ix-fg-1);
}

.ix-saved-views-label {
  margin-left: 0.25rem;
  font-size: 0.78125rem;
  color: var(--ix-fg-3);
}
</style>
