<script setup lang="ts">
import { ChevronDown, Filter } from "@lucide/vue"

/**
 * The facet list itself (board 02 `.facet`, board 14).
 *
 * Board 94 moves this body between three containers — inline, a popover, a
 * bottom sheet — without changing a single count or selection: the fields, the
 * bars, the counts and the "filtered locally" note are the same nodes in every
 * container, which is why the body is its own component rather than being
 * duplicated per placement.
 *
 * Each facet is a `fieldset` with a `legend`, and each value is a labelled
 * checkbox whose accessible name includes the count, so the counts survive a
 * screen reader and the panel is operable with the keyboard alone. The mini bar
 * is decoration behind the label, not the signal.
 */
withDefaults(
  defineProps<{
    facets: IxFacet[]
    /** Result count for the "Filtered locally · N loaded" honesty note. */
    localCount?: number
    localNote?: string
  }>(),
  { localCount: undefined, localNote: undefined },
)

const max = (facet: IxFacet): number => Math.max(1, ...facet.values.map((value) => value.count))

const emit = defineEmits<{
  toggle: [field: string, value: string, selected: boolean]
  clear: []
}>()
</script>

<script lang="ts">
/**
 * Types live in a plain `<script>` block so the panel and the pages can import
 * them; `<script setup>` cannot carry ES module exports.
 */
export type IxFacetValue = {
  value: string
  label: string
  count: number
  selected?: boolean
}

export type IxFacet = {
  field: string
  label: string
  values: IxFacetValue[]
  /** Renders the count-proportional bar behind each row. */
  bars?: boolean
}
</script>

<template>
  <div class="ix-facets-body ix-scroll">
    <details v-for="facet in facets" :key="facet.field" class="ix-facet" open>
      <summary class="ix-facet-summary">
        <span>{{ facet.label }}</span>
        <ChevronDown class="ix-facet-chevron" :size="12" :stroke-width="1.9" aria-hidden="true" />
      </summary>
      <fieldset class="ix-facet-values">
        <legend class="sr-only">{{ facet.label }}</legend>
        <label
          v-for="option in facet.values"
          :key="option.value"
          class="ix-facet-row"
          :data-selected="option.selected ? 'true' : undefined"
        >
          <input
            type="checkbox"
            class="ix-facet-check"
            :checked="Boolean(option.selected)"
            @change="emit('toggle', facet.field, option.value, !option.selected)"
          >
          <span v-if="facet.bars" class="ix-facet-bar" aria-hidden="true">
            <span :style="{ width: `${(option.count / max(facet)) * 100}%` }" />
          </span>
          <span class="ix-facet-label">{{ option.label }}</span>
          <span class="ix-facet-count">{{ option.count.toLocaleString("en-US") }}</span>
        </label>
      </fieldset>
    </details>

    <p v-if="localCount !== undefined" class="ix-facets-note">
      <Filter :size="12" :stroke-width="1.75" aria-hidden="true" />
      {{ localNote ?? `Filtered locally · ${localCount.toLocaleString("en-US")} loaded` }}
    </p>

    <slot />
  </div>
</template>

<style scoped>
.ix-facets-body {
  min-height: 0;
  flex: 1;
  overflow: auto;
  padding: 0.75rem 1rem 1rem;
}

.ix-facet + .ix-facet {
  margin-top: 1.125rem;
}

.ix-facet-summary {
  display: flex;
  cursor: pointer;
  list-style: none;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 0.5rem;
  font-size: 0.75rem;
  font-weight: 500;
  color: var(--ix-fg-3);
}

.ix-facet-summary::-webkit-details-marker {
  display: none;
}

.ix-facet-chevron {
  transition: transform 150ms ease;
}

.ix-facet:not([open]) .ix-facet-chevron {
  transform: rotate(-90deg);
}

.ix-facet-values {
  margin: 0;
  padding: 0;
  border: 0;
}

.ix-facet-row {
  position: relative;
  display: flex;
  height: 1.625rem;
  cursor: pointer;
  align-items: center;
  gap: 0.5rem;
  border-radius: 4px;
  font-size: 0.8125rem;
  color: var(--ix-fg-2);
}

.ix-facet-row:hover {
  color: var(--ix-fg-1);
}

.ix-facet-check {
  width: 0.875rem;
  height: 0.875rem;
  flex: none;
  margin: 0;
  accent-color: var(--ix-accent);
}

.ix-facet-bar {
  /* The bar is its own column between the label and the count (board 02): drawn
     behind the label it made the value hard to read, which the design never
     intended and a selected row made worse. */
  position: absolute;
  top: 0.3125rem;
  right: 2.5rem;
  bottom: 0.3125rem;
  left: auto;
  width: 3.5rem;
  z-index: 0;
  overflow: hidden;
  border-radius: 2px;
  background: var(--ix-raised);
}

.ix-facet-bar > span {
  display: block;
  height: 100%;
  background: var(--ix-fg-off);
}

.ix-facet-row[data-selected="true"] .ix-facet-bar > span {
  background: var(--ix-fg-1);
}

.ix-facet-label {
  position: relative;
  z-index: 1;
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  /* Clears the bar and the count when the facet draws bars. */
  padding-left: 0.25rem;
  padding-right: 4.25rem;
}

.ix-facet-row[data-selected="true"] .ix-facet-label {
  color: var(--ix-fg-1);
  font-weight: 500;
}

.ix-facet-count {
  position: relative;
  z-index: 1;
  flex: none;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-3);
}

.ix-facets-note {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  margin-top: 1rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding-top: 0.625rem;
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}
</style>
