<script setup lang="ts">
import { computed, ref } from "vue"
import { Filter, Layers } from "@lucide/vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import { toTokens, type QueryState } from "@/lib/query"
import { DIRECTIVE_GROUP_FIELDS, DIRECTIVE_GROUP_LABELS } from "@/lib/directive-view"

/**
 * The Directives query bar (board 31 `.qb`, board 03).
 *
 * It is the house `IxQueryBar` with the board's trailing controls: the `Filters`
 * chip (keyboard `F`) that toggles the facet panel, and the `Group by:` select.
 * Tokens are the parsed clauses, so the bar and the facet panel edit one
 * `QueryState` that the page round-trips through `?q=…`; Backspace in an empty
 * field removes the last token.
 *
 * There is no separate `F` builder popover here, unlike the Sessions index: the
 * builder's job is to prefill the field name, and `IxQueryBar` owns its input, so
 * a popover could only emit a clause the reader never chose. The facet panel is
 * the structured editor the board's chip opens, and it lists the fields with
 * their live counts.
 *
 * The placeholder is board 31's sentence verbatim. It names "change note",
 * which no served contract carries: the field is listed because the board lists
 * it, and the panel's own facets remain the fields that filter.
 */
const props = defineProps<{
  state: QueryState
  filtersOpen: boolean
}>()

const emit = defineEmits<{
  submit: [text: string]
  remove: [index: number]
  "toggle-filters": []
  group: [value: string | null]
}>()

const bar = ref<InstanceType<typeof IxQueryBar> | null>(null)
const tokens = computed(() => toTokens(props.state))

function focus(): void {
  bar.value?.focus()
}

defineExpose({ focus })
</script>

<template>
  <IxQueryBar
    ref="bar"
    :tokens="tokens"
    placeholder="Filter by agent, version, injection mode, change note…"
    label="Filter directives"
    @submit="emit('submit', $event)"
    @remove="emit('remove', $event)"
  >
    <template #actions>
      <button
        type="button"
        class="inline-flex h-6 items-center gap-1.5 rounded border px-2 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        :class="filtersOpen ? 'border-accent bg-accent-tint text-fg-1' : 'border-line bg-raised text-fg-2 hover:text-fg-1'"
        :aria-expanded="filtersOpen"
        :aria-controls="filtersOpen ? 'directive-filters' : undefined"
        @click="emit('toggle-filters')"
      >
        <Filter :size="12" :stroke-width="2" aria-hidden="true" />
        Filters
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
          <option v-for="field in DIRECTIVE_GROUP_FIELDS" :key="field" :value="field">
            {{ DIRECTIVE_GROUP_LABELS[field] }}
          </option>
        </select>
      </label>
    </template>
  </IxQueryBar>
</template>
