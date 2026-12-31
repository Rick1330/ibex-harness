<script setup lang="ts">
import { computed, ref, watch } from "vue"
import { Filter, Layers, Plus, Search } from "@lucide/vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxQueryToken from "@/components/ix/IxQueryToken.vue"
import { toTokens, type QueryState } from "@/lib/query"

/**
 * The Sessions query bar (board 14 `.qb`, board 03).
 *
 * It is composed from the frozen parts — `IxQueryToken` renders the parsed
 * clauses and `IxFilterPopover` is the `F` builder — rather than from
 * `IxQueryBar`, for one reason: `IxQueryBar`'s input is a `textbox` that only
 * commits on Enter, while this page's free-text field filters as the reader types
 * (the frozen browser suite drives it with `fill()`, and a search box that needs
 * Enter is a worse control). The frame, height and controls are the board's.
 *
 * One state, three editors: this bar, the facet panel and the builder all edit
 * the same `QueryState`, which the page round-trips through `?q=…`.
 */
const props = defineProps<{
  state: QueryState
  filtersOpen: boolean
  /**
   * The id of the panel this toggle controls.
   *
   * Required, not defaulted: the id must be the one the panel on *this* page
   * renders, and a default would silently point an agent tab at the organization
   * index's panel. See `app/lib/filter-panels.ts`.
   */
  panelId: string
  /** The free-text clause, mirrored from the URL. */
  searchText: string
  /** Board-specific prompt; the Sessions index keeps its own default. */
  placeholder?: string
  /** The grouping choices this list supports; the default is the organization index. */
  groupOptions?: { value: string; label: string }[]
}>()

const emit = defineEmits<{
  search: [value: string]
  submit: [text: string]
  remove: [index: number]
  "toggle-filters": []
  group: [value: string | null]
}>()

const DEFAULT_GROUP_OPTIONS = [
  { value: "agent", label: "agent" },
  { value: "status", label: "status" },
]

const FIELDS: { group: string; field: string; label: string }[] = [
  { group: "Conversation", field: "text", label: "text contains" },
  { group: "Conversation", field: "external_id", label: "external id" },
  { group: "Agent and model", field: "agent", label: "agent" },
  { group: "Agent and model", field: "model", label: "model" },
  { group: "Agent and model", field: "provider", label: "provider" },
  { group: "Behavior", field: "status", label: "status" },
  { group: "Behavior", field: "tool", label: "tool called" },
  { group: "Behavior", field: "has:memory_extracted", label: "has memory extracted" },
  { group: "Behavior", field: "has:memory_recalled", label: "has memory recalled" },
  { group: "Numbers", field: "turns", label: "turns" },
  { group: "Numbers", field: "tokens", label: "tokens" },
  { group: "Numbers", field: "latency", label: "latency" },
  { group: "Numbers", field: "recalled", label: "recalled count" },
]

const BOARD_PLACEHOLDER =
  "Search the conversation text, user, or id…  e.g. “order” user:u_4f2a -status:error"

const draft = ref(props.searchText)
const input = ref<HTMLInputElement | null>(null)

// External edits (a removed token, a saved view, a cleared list) own the field;
// keystrokes do not, so the caret never jumps while typing.
watch(
  () => props.searchText,
  (value) => {
    if (value !== draft.value) draft.value = value
  },
)

/**
 * The tokens the bar renders, each with its clause index.
 *
 * A positive free-text clause is what the search field already shows; rendering
 * it as a chip too would print the search twice. A *negated* text clause is not
 * in the field, so it keeps its chip. The index is the clause's own, so removing
 * a chip removes the clause the reader sees and not an offset into a filtered
 * list.
 */
const tokens = computed(() => {
  const views = toTokens(props.state)
  return views
    .map((view, index) => ({ view, index }))
    .filter(({ index }) => {
      const clause = props.state.clauses[index]
      return !(clause?.type === "text" && !clause.negated)
    })
})

function onInput(event: Event): void {
  // Read the field, not `draft`: `v-model` and this listener share one `input`
  // event, and the value must be the one the reader just typed whichever order
  // Vue attaches them in.
  const value = (event.target as HTMLInputElement).value
  draft.value = value
  emit("search", value)
}

function onField(field: string): void {
  if (field.startsWith("has:")) {
    emit("submit", field)
    return
  }
  draft.value = field === "text" ? "" : `${field}:`
  input.value?.focus()
}

function focus(): void {
  input.value?.focus()
  input.value?.select()
}

defineExpose({ focus })
</script>

<template>
  <div class="flex min-w-0 flex-none flex-wrap items-center gap-2 rounded-[10px] border border-line-strong bg-surface py-1.5 pr-2 pl-3 md:flex-nowrap">
    <Search :size="16" :stroke-width="1.75" class="shrink-0 text-fg-3" aria-hidden="true" />

    <ul v-if="tokens.length" class="flex min-w-0 flex-wrap items-center gap-1.5" aria-label="Active filters">
      <li v-for="entry in tokens" :key="`${entry.view.field}-${entry.view.value}-${entry.index}`" class="flex max-w-full">
        <IxQueryToken
          :field="entry.view.field"
          :value="entry.view.value"
          :negated="entry.view.negated"
          removable
          @remove="emit('remove', entry.index)"
        />
      </li>
    </ul>

    <input
      ref="input"
      v-model="draft"
      type="search"
      class="min-h-6 min-w-24 flex-1 border-0 bg-transparent text-[0.84375rem] text-fg-1 outline-none placeholder:text-fg-3"
      aria-label="Search sessions"
      :placeholder="state.clauses.length ? 'Add filter' : placeholder ?? BOARD_PLACEHOLDER"
      autocomplete="off"
      spellcheck="false"
      @input="onInput"
      @keydown.enter.prevent="draft.trim() && emit('submit', draft)"
    >

    <div class="flex shrink-0 items-center gap-1.5">
      <IxFilterPopover :fields="FIELDS" @select="onField">
        <template #trigger>
          <button
            type="button"
            class="inline-flex size-7 items-center justify-center rounded border border-line bg-raised text-fg-2 transition-colors hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            aria-label="Build a filter"
            title="Build a filter (F)"
          >
            <Plus :size="13" :stroke-width="2" aria-hidden="true" />
          </button>
        </template>
      </IxFilterPopover>

      <button
        type="button"
        class="inline-flex h-6 items-center gap-1.5 rounded border px-2 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        :class="filtersOpen ? 'border-accent bg-accent-tint text-fg-1' : 'border-line bg-raised text-fg-2 hover:text-fg-1'"
        :aria-expanded="filtersOpen"
        :aria-controls="filtersOpen ? panelId : undefined"
        @click="emit('toggle-filters')"
      >
        <Filter :size="12" :stroke-width="2" aria-hidden="true" />
        Filter facets
        <kbd class="rounded border border-line px-1 font-mono text-[0.625rem] text-fg-3">F</kbd>
      </button>

      <label class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2">
        <Layers :size="12" :stroke-width="2" aria-hidden="true" />
        <span class="sr-only">Group by</span>
        <span aria-hidden="true">Group by:</span>
        <select
          class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
          aria-label="Group by"
          :value="state.group ?? ''"
          @change="emit('group', ($event.target as HTMLSelectElement).value || null)"
        >
          <option value="">none</option>
          <option v-for="option in groupOptions ?? DEFAULT_GROUP_OPTIONS" :key="option.value" :value="option.value">
            {{ option.label }}
          </option>
        </select>
      </label>
    </div>
  </div>
</template>
