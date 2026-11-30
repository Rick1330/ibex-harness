<script setup lang="ts">
import { computed, ref } from "vue"
import { Check } from "@lucide/vue"
import { PopoverContent, PopoverRoot, PopoverTrigger } from "reka-ui"
import { EXPLORE_NOT_EXPOSED_COLUMNS, type ExploreColumnId } from "@/lib/explore-view"

/**
 * The "Columns" chooser (board 12).
 *
 * A column is a read decision, so the menu names what each optional column needs:
 * Model, Recall and Tools are not in the list contract, and turning one on shows
 * the not-exposed marker rather than a value. The choice is view state, not URL
 * state, because it does not change what is read.
 */
const props = defineProps<{ modelValue: ExploreColumnId[] }>()
const emit = defineEmits<{ "update:modelValue": [value: ExploreColumnId[]] }>()

const open = ref(false)

function toggle(id: ExploreColumnId): void {
  const next = props.modelValue.includes(id)
    ? props.modelValue.filter((column) => column !== id)
    : EXPLORE_NOT_EXPOSED_COLUMNS.map((column) => column.key).filter(
        (key) => key === id || props.modelValue.includes(key),
      )
  emit("update:modelValue", next)
}

const count = computed(() => props.modelValue.length)
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <button
        type="button"
        class="ix-button-secondary inline-flex h-7 items-center gap-1.5 px-2 text-xs"
        :aria-label="`Columns: ${count} optional column${count === 1 ? '' : 's'} shown`"
      >
        Columns
        <span class="font-mono text-fg-3">{{ count }}/{{ EXPLORE_NOT_EXPOSED_COLUMNS.length }}</span>
      </button>
    </PopoverTrigger>
    <PopoverContent align="end" :side-offset="6" class="z-50 w-64 rounded-lg border border-line bg-overlay p-1.5 shadow-lg">
      <p class="px-2 py-1 text-[0.6875rem] leading-4 text-fg-3">
        These columns are not in operator.trace-list.v1. Shown as a column, they render the not-exposed marker.
      </p>
      <button
        v-for="column in EXPLORE_NOT_EXPOSED_COLUMNS"
        :key="column.key"
        type="button"
        role="menuitemcheckbox"
        :aria-checked="modelValue.includes(column.key)"
        class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs text-fg-2 hover:bg-raised hover:text-fg-1"
        @click="toggle(column.key)"
      >
        <span class="flex size-3.5 items-center justify-center rounded-sm border border-line-strong">
          <Check v-if="modelValue.includes(column.key)" :size="10" :stroke-width="2.5" aria-hidden="true" />
        </span>
        <span class="flex-1">{{ column.header }}</span>
        <span class="font-mono text-[0.625rem] text-fg-3">{{ column.needs }}</span>
      </button>
    </PopoverContent>
  </PopoverRoot>
</template>
