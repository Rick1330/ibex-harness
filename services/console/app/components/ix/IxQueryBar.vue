<script setup lang="ts">
import { ref } from "vue"
import { Search } from "@lucide/vue"
import type { IxQueryTokenView } from "@/lib/query"

/**
 * `IxQueryBar`: the one filtering surface (board 02 `.qb`, spec §7).
 *
 * Tokens are parse output — the page owns the query language and passes the
 * token list; the bar renders them, mirrors the raw text, and reports edits.
 * `Backspace` in an empty input removes the last token, matching the design.
 * Trailing controls (Filters, Group by, Save view) come through `actions`.
 */
const props = withDefaults(
  defineProps<{
    tokens: IxQueryTokenView[]
    /** Raw text, so the field shows exactly what was typed. */
    text?: string
    placeholder?: string
    /** Accessible name of the input, defaulting to the bar's purpose. */
    label?: string
    disabled?: boolean
  }>(),
  {
    text: "",
    placeholder: "Search the conversation text, user, or id…  e.g. “order” -status:error",
    label: "Filter query",
    disabled: false,
  },
)

const emit = defineEmits<{
  /** The reader submitted a clause (Enter). */
  submit: [text: string]
  /** The reader asked to remove the filter at `index`. */
  remove: [index: number]
  /** Backspace on an empty input, with no tokens left to remove. */
  empty: []
}>()

const input = ref<HTMLInputElement | null>(null)
const draft = ref("")

function focus(): void {
  input.value?.focus()
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Enter") {
    event.preventDefault()
    const value = draft.value.trim()
    if (value) emit("submit", value)
    return
  }
  if (event.key === "Backspace" && draft.value === "") {
    const last = props.tokens.length - 1
    if (last >= 0) {
      event.preventDefault()
      emit("remove", last)
    } else {
      emit("empty")
    }
  }
}

defineExpose({ focus })
</script>

<template>
  <div class="ix-query-bar" :data-disabled="disabled ? 'true' : undefined">
    <Search class="ix-query-icon" :size="16" :stroke-width="1.75" aria-hidden="true" />
    <ul v-if="tokens.length" class="ix-query-tokens" aria-label="Active filters">
      <li v-for="(token, index) in tokens" :key="`${token.field}-${token.value}-${index}`">
        <IxQueryToken
          :field="token.field"
          :value="token.value"
          :negated="token.negated"
          removable
          @remove="emit('remove', index)"
        />
      </li>
    </ul>
    <input
      ref="input"
      v-model="draft"
      type="text"
      class="ix-query-input"
      :aria-label="label"
      :placeholder="tokens.length ? 'Add filter' : placeholder"
      :disabled="disabled"
      spellcheck="false"
      autocomplete="off"
      @keydown="onKeydown"
    >
    <div class="ix-query-actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.ix-query-bar {
  display: flex;
  min-height: var(--ix-query-bar-height);
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.25rem 0.5rem;
  border: 1px solid var(--ix-line);
  border-radius: 7px;
  padding: 0.25rem 0.75rem;
  background: var(--ix-surface);
}

.ix-query-icon {
  flex: none;
  color: var(--ix-fg-3);
}

.ix-query-tokens {
  display: flex;
  min-width: 0;
  flex: 0 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.375rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.ix-query-tokens li {
  display: flex;
  min-width: 0;
}

.ix-query-input {
  min-width: 4rem;
  flex: 1;
  border: 0;
  background: transparent;
  font-size: 0.84375rem;
  color: var(--ix-fg-1);
}

.ix-query-input::placeholder {
  color: var(--ix-fg-3);
}

.ix-query-input:focus-visible {
  outline: none;
}

.ix-query-actions {
  display: flex;
  min-width: 0;
  max-width: 100%;
  flex: 0 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.375rem;
}
</style>
