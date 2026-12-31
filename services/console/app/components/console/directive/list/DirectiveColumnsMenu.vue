<script setup lang="ts">
import { nextTick, ref } from "vue"
import { onClickOutside } from "@vueuse/core"
import { Check, Columns3 } from "@lucide/vue"
import {
  DIRECTIVE_OPTIONAL_COLUMNS,
  directiveColumnVisible,
  toggleDirectiveColumn,
  type DirectiveColumnId,
} from "@/lib/directive-view"

const props = defineProps<{ modelValue: DirectiveColumnId[] }>()
const emit = defineEmits<{ "update:modelValue": [value: DirectiveColumnId[]] }>()

const open = ref(false)
const root = ref<HTMLElement | null>(null)
const trigger = ref<HTMLButtonElement | null>(null)

onClickOutside(root, () => {
  open.value = false
})

/**
 * Closing with `v-if` removes the focused switch (or the panel itself) from the
 * DOM, so Escape returns focus to the trigger; a click outside is not a
 * keyboard dismissal and leaves focus wherever the reader put it.
 */
async function dismissMenu(): Promise<void> {
  if (!open.value) return
  open.value = false
  await nextTick()
  trigger.value?.focus()
}

function toggle(id: DirectiveColumnId): void {
  emit("update:modelValue", toggleDirectiveColumn(props.modelValue, id))
}
</script>

<template>
  <div ref="root" class="relative" @keydown.esc.stop.prevent="dismissMenu">
    <button
      ref="trigger"
      type="button"
      class="ix-button-secondary inline-flex h-7 items-center gap-1.5 px-2 text-xs"
      :aria-expanded="open"
      :aria-controls="open ? 'directive-columns' : undefined"
      @click="open = !open"
    >
      <Columns3 :size="13" :stroke-width="2" aria-hidden="true" />
      Columns
    </button>

    <fieldset
      v-if="open"
      id="directive-columns"
      class="absolute right-0 z-20 mt-1 w-52 rounded-lg border border-line bg-surface p-1.5 shadow-lg"
    >
      <legend class="ix-label px-1.5 pt-1 pb-1.5">Optional columns</legend>
      <button
        v-for="column in DIRECTIVE_OPTIONAL_COLUMNS"
        :key="column.id"
        type="button"
        role="switch"
        :aria-checked="directiveColumnVisible(modelValue, column.id)"
        class="flex w-full items-center justify-between gap-2 rounded px-1.5 py-1.5 text-xs text-fg-2 transition-colors hover:bg-raised hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        @click="toggle(column.id)"
      >
        {{ column.label }}
        <Check
          v-if="directiveColumnVisible(modelValue, column.id)"
          :size="12"
          :stroke-width="2.2"
          class="text-ok"
          aria-hidden="true"
        />
        <span v-else class="size-3" aria-hidden="true" />
      </button>
    </fieldset>
  </div>
</template>
