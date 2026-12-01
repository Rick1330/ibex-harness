<script setup lang="ts">
import { computed } from "vue"
import { AlertTriangle, Loader } from "@lucide/vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import PaletteResultRow from "./PaletteResultRow.vue"
import { optionElementId } from "@/lib/search-reducer"
import type { PaletteSection } from "@/lib/search-sections"
import type { PaletteRow, PaletteScopeFilter } from "@/lib/search-model"

/**
 * The results list: grouped in the board's order, with one navigable row order
 * shared by `↑`/`↓`.
 *
 * States: results, `Recent`, a failed Agents read (with the contract and a retry),
 * a pending Agents read, the not-available block naming each contract, and the
 * board's no-match copy. A failed read never turns into "nothing matched": the
 * contract line renders beside the empty state so the two claims stay distinct.
 */
const props = defineProps<{
  sections: PaletteSection[]
  navigable: PaletteRow[]
  activeIndex: number
  terms: string[]
  resultsId: string
  filter: PaletteScopeFilter
}>()

const emit = defineEmits<{
  select: [row: PaletteRow]
  activate: [index: number]
  retry: []
}>()

const activeRowId = computed(() => props.navigable[props.activeIndex]?.id ?? null)

function indexOf(row: PaletteRow): number {
  return props.navigable.findIndex((entry) => entry.id === row.id)
}

const onlyUnavailable = computed(
  () => props.sections.length > 0 && props.sections.every((section) => section.kind === "unavailable"),
)
const emptyScope = computed(() =>
  props.sections.some((section) => section.kind === "scope" && section.rows.length === 0),
)

/** The board's no-match copy, unless a section already explains the emptiness. */
const showNoMatch = computed(
  () =>
    props.navigable.length === 0 &&
    !emptyScope.value &&
    !(props.filter !== "all" && onlyUnavailable.value),
)
</script>

<template>
  <div :id="props.resultsId" class="ix-palette-results" role="group" aria-label="Results" tabindex="0">
    <template v-for="section in props.sections" :key="section.key">
      <section
        class="ix-palette-section"
        role="group"
        :aria-labelledby="`ix-palette-group-${section.key}`"
      >
        <h2 :id="`ix-palette-group-${section.key}`" class="ix-palette-group">{{ section.label }}</h2>

        <template v-if="section.kind === 'recent' || section.kind === 'scope'">
          <p v-if="section.rows.length === 0" class="ix-palette-hint">
            Type a name, provider, model, status or tag.
          </p>
          <PaletteResultRow
            v-for="row in section.rows"
            :key="row.id"
            :row="row"
            :terms="props.terms"
            :option-id="optionElementId(row.id)"
            :active="row.id === activeRowId"
            @select="emit('select', row)"
            @activate="emit('activate', indexOf(row))"
          />
        </template>

        <p v-else-if="section.kind === 'pending'" class="ix-palette-notice">
          <Loader class="ix-palette-notice-icon" :size="14" :stroke-width="1.75" aria-hidden="true" />
          Searching agents…
        </p>

        <div v-else-if="section.kind === 'error'" class="ix-palette-notice" role="note">
          <AlertTriangle class="ix-palette-notice-icon" :size="14" :stroke-width="1.75" aria-hidden="true" />
          <span class="ix-palette-notice-text">Agents search failed. Nothing is shown rather than stale rows.</span>
          <span class="ix-palette-notice-source">{{ section.meta }}</span>
          <button type="button" class="ix-palette-retry" @click="emit('retry')">Retry</button>
        </div>

        <template v-else-if="section.kind === 'unavailable'">
          <IxNotExposed
            v-for="scope in section.scopes"
            :key="scope.id"
            :label="scope.chip"
            :reason="scope.reason ?? 'no text query'"
            :source="scope.source"
          />
        </template>
      </section>
    </template>

    <p v-if="showNoMatch" class="ix-palette-nomatch">
      <strong>No matching pages.</strong>
      <span>Results match titles and message text, then ids.</span>
    </p>
  </div>
</template>

<style scoped>
.ix-palette-results {
  min-height: 0;
  flex: 1;
  overflow-y: auto;
  padding: 0 0 0.25rem;
}

.ix-palette-results:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.ix-palette-section {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}

.ix-palette-group {
  margin: 0;
  padding: 0.625rem 0.875rem 0.25rem;
  font-size: 0.71875rem;
  font-weight: 500;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--ix-fg-3);
}

.ix-palette-hint,
.ix-palette-notice,
.ix-palette-nomatch {
  margin: 0;
  padding: 0.375rem 0.875rem 0.625rem;
  font-size: 0.8125rem;
  line-height: 1.25rem;
  color: var(--ix-fg-3);
}

.ix-palette-notice {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0.875rem;
}

.ix-palette-notice-icon {
  flex: none;
  color: var(--ix-fg-3);
}

.ix-palette-notice-text {
  flex: 1;
  min-width: 0;
}

.ix-palette-notice-source {
  flex: none;
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  color: var(--ix-fg-3);
}

.ix-palette-retry {
  flex: none;
  height: 1.375rem;
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.4375rem;
  background: var(--ix-raised);
  font-size: 0.75rem;
  color: var(--ix-fg-1);
}

.ix-palette-retry:hover {
  border-color: var(--ix-line-strong);
}

.ix-palette-nomatch {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  padding: 1.125rem 0.875rem 1.375rem;
}

.ix-palette-nomatch strong {
  font-weight: 500;
  color: var(--ix-fg-1);
}
</style>
