<script setup lang="ts">
import { computed } from "vue"
import { highlight } from "@/lib/search-rank"
import { paletteScope, type PaletteRow } from "@/lib/search-model"

/**
 * One result row (board 06): scope icon, primary label with the match accented,
 * the mono secondary detail, the scope chip, and — while it is the active row —
 * the `↵` hint that says Enter opens it.
 *
 * The row is a `button`: the frozen e2e specs locate results by role, and
 * `role="option"` would take that role away. `aria-activedescendant` on the field
 * points at this element's id, which is what a screen reader reads while the
 * operator arrows through the list.
 */
const props = defineProps<{
  row: PaletteRow
  /** Element id, so the field can name this row as the active descendant. */
  optionId: string
  active: boolean
  /** Query terms, for the accented match. */
  terms: string[]
}>()

const emit = defineEmits<{ select: []; activate: [] }>()

const segments = computed(() => highlight(props.row.label, props.terms))
const scopeChip = computed(() => paletteScope(props.row.scope).chip)
</script>

<template>
  <button
    :id="props.optionId"
    type="button"
    class="ix-palette-row"
    :data-active="props.active ? 'true' : undefined"
    :tabindex="-1"
    @click="emit('select')"
    @mouseenter="emit('activate')"
    @focus="emit('activate')"
  >
    <component :is="props.row.icon" class="ix-palette-row-icon" :size="15" :stroke-width="1.75" aria-hidden="true" />
    <span class="ix-palette-row-label">
      <template v-for="(segment, index) in segments" :key="index">
        <span v-if="segment.match" class="ix-palette-row-match">{{ segment.text }}</span>
        <template v-else>{{ segment.text }}</template>
      </template>
    </span>
    <span class="ix-palette-row-detail" :title="props.row.detail">{{ props.row.detail }}</span>
    <span class="ix-palette-row-chip">{{ scopeChip }}</span>
    <kbd v-if="props.active" class="ix-palette-row-enter" aria-hidden="true">↵</kbd>
  </button>
</template>

<style scoped>
.ix-palette-row {
  display: flex;
  width: 100%;
  height: 2.5rem;
  flex: none;
  align-items: center;
  gap: 0.75rem;
  padding: 0 0.875rem;
  border: 0;
  background: transparent;
  text-align: left;
  color: var(--ix-fg-1);
}

.ix-palette-row[data-active="true"] {
  background: var(--ix-raised);
}

.ix-palette-row-icon {
  flex: none;
  color: var(--ix-fg-3);
}

.ix-palette-row-label {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.84375rem;
}

.ix-palette-row-match {
  font-weight: 500;
  color: var(--ix-accent);
}

/* Shrinks before the primary label does, and truncates with the full value in
   `title`: an agent with no provider or model recorded has the longest line. */
.ix-palette-row-detail {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 40%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: var(--ix-fg-3);
}

.ix-palette-row-chip {
  flex: none;
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.375rem;
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  line-height: 1.125rem;
  color: var(--ix-fg-3);
  white-space: nowrap;
}

.ix-palette-row-enter {
  flex: none;
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.25rem;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  line-height: 1.125rem;
  color: var(--ix-fg-3);
}
</style>
