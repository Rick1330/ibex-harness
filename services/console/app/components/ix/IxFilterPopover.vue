<script setup lang="ts">
import { computed, ref } from "vue"
import { PopoverContent, PopoverRoot, PopoverTrigger } from "reka-ui"
import { Search, Tag } from "@lucide/vue"

/**
 * `IxFilterPopover`: the `F` filter builder (board 03, spec §7).
 *
 * A grouped field list with a search box; choosing a field emits it and closes,
 * so the page can append a clause to the same query the bar and facets edit.
 * `reka-ui` supplies the focus trap, Escape handling and focus restoration.
 * Read-only: it never writes a value, only names the field.
 */
export type IxFilterField = {
  group: string
  field: string
  label: string
}

const props = withDefaults(
  defineProps<{
    fields: IxFilterField[]
    /** Accessible trigger label; the trigger itself comes from the slot. */
    label?: string
  }>(),
  { label: "Filter builder" },
)

const emit = defineEmits<{ select: [field: string] }>()

const open = ref(false)
const query = ref("")

const groups = computed(() => {
  const needle = query.value.trim().toLowerCase()
  const matches = props.fields.filter(
    (field) =>
      !needle ||
      field.field.toLowerCase().includes(needle) ||
      field.label.toLowerCase().includes(needle) ||
      field.group.toLowerCase().includes(needle),
  )
  const byGroup = new Map<string, IxFilterField[]>()
  for (const field of matches) {
    byGroup.set(field.group, [...(byGroup.get(field.group) ?? []), field])
  }
  return [...byGroup.entries()].map(([group, items]) => ({ group, items }))
})

function choose(field: string): void {
  emit("select", field)
  open.value = false
}
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <slot name="trigger" />
    </PopoverTrigger>
    <PopoverContent
      align="end"
      :side-offset="6"
      class="ix-filter-popover"
      :aria-label="label"
    >
      <div class="ix-filter-search">
        <Search :size="15" :stroke-width="1.75" aria-hidden="true" />
        <input
          v-model="query"
          type="search"
          class="ix-filter-input"
          aria-label="Filter by field"
          placeholder="Filter by field…"
        >
        <kbd class="ix-filter-kbd">F</kbd>
      </div>
      <div class="ix-filter-list ix-scroll">
        <section v-for="group in groups" :key="group.group" class="ix-filter-group">
          <h3 class="ix-filter-group-label">{{ group.group }}</h3>
          <button
            v-for="field in group.items"
            :key="field.field"
            type="button"
            class="ix-filter-option"
            @click="choose(field.field)"
          >
            <Tag :size="13" :stroke-width="1.75" aria-hidden="true" />
            <span class="ix-filter-option-label">{{ field.label }}</span>
            <span class="ix-filter-option-field">{{ field.field }}</span>
          </button>
        </section>
        <p v-if="groups.length === 0" class="ix-filter-empty">No field matches “{{ query }}”.</p>
      </div>
    </PopoverContent>
  </PopoverRoot>
</template>

<style scoped>
.ix-filter-popover {
  z-index: 50;
  width: 21rem;
  overflow: hidden;
  border: 1px solid var(--ix-line-strong);
  border-radius: 12px;
  background: var(--ix-overlay);
  box-shadow: 0 24px 60px color-mix(in srgb, var(--ix-canvas) 55%, transparent);
}

.ix-filter-search {
  display: flex;
  height: 2.625rem;
  align-items: center;
  gap: 0.5rem;
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.75rem;
  color: var(--ix-fg-3);
}

.ix-filter-input {
  min-width: 0;
  flex: 1;
  border: 0;
  background: transparent;
  font-size: 0.84375rem;
  color: var(--ix-fg-1);
}

.ix-filter-input:focus-visible {
  outline: none;
}

.ix-filter-kbd {
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.3125rem;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}

.ix-filter-list {
  max-height: 22rem;
  overflow: auto;
  padding: 0.375rem;
}

.ix-filter-group + .ix-filter-group {
  margin-top: 0.375rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding-top: 0.375rem;
}

.ix-filter-group-label {
  padding: 0.5rem 0.625rem 0.1875rem;
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  font-weight: 400;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--ix-fg-3);
}

.ix-filter-option {
  display: flex;
  height: 1.875rem;
  width: 100%;
  align-items: center;
  gap: 0.5rem;
  border-radius: 6px;
  padding: 0 0.625rem;
  font-size: 0.84375rem;
  color: var(--ix-fg-2);
  text-align: left;
}

.ix-filter-option:hover {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}

.ix-filter-option-label {
  min-width: 0;
  flex: 1;
}

.ix-filter-option-field {
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}

.ix-filter-empty {
  padding: 1rem 0.625rem;
  font-size: 0.8125rem;
  color: var(--ix-fg-3);
}
</style>
