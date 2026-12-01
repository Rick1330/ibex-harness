<script setup lang="ts">
import { Search } from "@lucide/vue"
import { ref } from "vue"
import IxQueryToken from "@/components/ix/IxQueryToken.vue"
import type { PaletteQuery, PaletteSuggestion } from "@/lib/search-query"

/**
 * The palette's query field (board 06, 54px): search icon, the committed clauses
 * as `IxQueryToken`s, the editable text, and the `esc` hint.
 *
 * The field is a launcher for the palette, not a second search box: it holds the
 * console query language, and every semantic decision is `parseQuery`'s. The
 * `combobox` role sits on a wrapper around the textbox so the required
 * `aria-expanded`/`aria-controls` pair is valid: `aria-expanded` is not allowed
 * on `searchbox`, and the results are buttons (`role="option"` would stop them
 * being buttons) — the deviation is recorded in the wave report.
 */
const props = defineProps<{
  query: PaletteQuery
  resultsId: string
  /** The active row's element id, for `aria-activedescendant`. */
  activeDescendant: string | null
  suggestions: PaletteSuggestion[]
}>()

const emit = defineEmits<{
  /** The reader typed: the new raw text. */
  "update:query": [value: string]
  keydown: [event: KeyboardEvent]
  complete: [suggestion: PaletteSuggestion]
}>()

const input = ref<HTMLInputElement | null>(null)

function focus(): void {
  input.value?.focus()
}

function onInput(event: Event): void {
  emit("update:query", (event.target as HTMLInputElement).value)
}

defineExpose({ focus })
</script>

<template>
  <div class="ix-palette-field">
    <Search class="ix-palette-field-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
    <ul v-if="props.query.tokens.length" class="ix-palette-tokens" aria-label="Active filters">
      <li v-for="(token, index) in props.query.tokens" :key="`${token.field}-${token.value}-${index}`">
        <IxQueryToken :field="token.field" :value="token.value" :negated="token.negated" />
      </li>
    </ul>
    <div
      class="ix-palette-combobox"
      role="combobox"
      :aria-expanded="true"
      :aria-controls="props.resultsId"
      aria-label="Search console"
    >
      <input
        ref="input"
        class="ix-palette-input"
        type="search"
        autocomplete="off"
        spellcheck="false"
        placeholder="Search, filter or jump"
        aria-label="Search pages"
        aria-autocomplete="list"
        :aria-controls="props.resultsId"
        :aria-activedescendant="props.activeDescendant ?? undefined"
        :value="props.query.raw"
        @input="onInput"
        @keydown="emit('keydown', $event)"
      >
    </div>
    <kbd class="ix-palette-kbd">esc</kbd>
  </div>

  <div v-if="props.suggestions.length" class="ix-palette-suggestions">
    <span class="ix-palette-suggestions-hint" aria-hidden="true">complete</span>
    <ul aria-label="Completions">
      <li v-for="suggestion in props.suggestions" :key="suggestion.id">
        <button type="button" class="ix-palette-suggestion" @mousedown.prevent @click="emit('complete', suggestion)">
          {{ suggestion.label }}
        </button>
      </li>
    </ul>
    <kbd class="ix-palette-kbd">tab</kbd>
  </div>
</template>

<style scoped>
.ix-palette-field {
  display: flex;
  min-height: 3.375rem;
  flex: none;
  align-items: center;
  gap: 0.625rem;
  border-bottom: 1px solid var(--ix-line);
  padding: 0 1rem;
}

.ix-palette-field-icon {
  flex: none;
  color: var(--ix-fg-3);
}

.ix-palette-tokens {
  display: flex;
  flex: none;
  align-items: center;
  gap: 0.375rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.ix-palette-tokens li {
  display: flex;
  min-width: 0;
}

.ix-palette-combobox {
  display: flex;
  min-width: 4rem;
  flex: 1;
  align-items: center;
}

.ix-palette-input {
  width: 100%;
  border: 0;
  background: transparent;
  font-size: 1rem;
  color: var(--ix-fg-1);
}

.ix-palette-input::placeholder {
  color: var(--ix-fg-3);
}

/* The platform's clear affordance duplicates Esc and adds a second, unnamed
   control inside the field; the palette closes on Esc and edits with Backspace. */
.ix-palette-input::-webkit-search-cancel-button,
.ix-palette-input::-webkit-search-decoration {
  -webkit-appearance: none;
  appearance: none;
}

.ix-palette-input:focus-visible {
  outline: none;
}

.ix-palette-kbd {
  flex: none;
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.3125rem;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  line-height: 1.125rem;
  color: var(--ix-fg-3);
}

.ix-palette-suggestions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 0.5rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.4375rem 1rem;
}

.ix-palette-suggestions-hint {
  flex: none;
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--ix-fg-3);
}

.ix-palette-suggestions ul {
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: 0.375rem;
  margin: 0;
  padding: 0;
  overflow-x: auto;
  list-style: none;
}

.ix-palette-suggestion {
  height: 1.375rem;
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.4375rem;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

.ix-palette-suggestion:hover {
  border-color: var(--ix-accent);
  color: var(--ix-fg-1);
}
</style>
