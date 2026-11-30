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

/**
 * The columns control (board 31's table header).
 *
 * Both optional columns are the two the served contract cannot fill, so hiding
 * them is also how a reader removes a column of dashed markers. They start
 * visible because the board draws them.
 *
 * Closing with `v-if` removes the focused switch from the DOM, so Escape puts
 * focus back on the trigger; a click outside is not a dismissal and leaves focus
 * where the reader put it.
 */
const props = defineProps<{ modelValue: DirectiveColumnId[] }>()
const emit = defineEmits<{ "update:modelValue": [value: DirectiveColumnId[]] }>()

const open = ref(false)
const root = ref<HTMLElement | null>(null)
const trigger = ref<HTMLButtonElement | null>(null)

onClickOutside(root, () => {
  open.value = false
})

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

    <div
      v-if="open"
      id="directive-columns"
      role="group"
      aria-label="Optional table columns"
      class="absolute right-0 z-20 mt-1 w-56 rounded-lg border border-line bg-surface p-1.5 shadow-lg"
    >
      <p class="ix-label px-1.5 pt-1 pb-1.5">Optional columns</p>
      <button
        v-for="column in DIRECTIVE_OPTIONAL_COLUMNS"
        :key="column.id"
        type="button"
        role="switch"
        :aria-checked="directiveColumnVisible(modelValue, column.id)"
        class="flex w-full items-center justify-between gap-2 rounded px-1.5 py-1.5 text-left text-xs text-fg-2 transition-colors hover:bg-raised hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        @click="toggle(column.id)"
      >
        {{ column.label }}
        <Check
          v-if="directiveColumnVisible(modelValue, column.id)"
          :size="12"
          :stroke-width="2.2"
          class="shrink-0 text-ok"
          aria-hidden="true"
        />
        <span v-else class="size-3 shrink-0" aria-hidden="true" />
      </button>
      <p class="mt-1 border-t border-line-subtle px-1.5 pt-1.5 text-[0.6875rem] leading-4 text-fg-3">
        Both optional columns need contracts no route serves yet; they render a dashed marker, not a value.
      </p>
    </div>
  </div>
</template>
