<script setup lang="ts">
import type { MemoryFacetValue } from "@/lib/memory-view"
import type { MemoryFlag } from "@/lib/memory-list"

/**
 * The Flags facet (board 20 `Contains PII 58`, `Pinned 12`, `Never retrieved 39`).
 *
 * Each flag is a live field on the memory record, so the counts are real and
 * computed against the current result: toggling one shows how many rows it would
 * keep. The row is a checkbox with a word, so the state is never colour alone.
 */
defineProps<{ values: MemoryFacetValue[] }>()

const emit = defineEmits<{ toggle: [flag: MemoryFlag] }>()
</script>

<template>
  <section class="flex flex-col gap-2" aria-labelledby="memory-flags-facet">
    <h3 id="memory-flags-facet" class="text-xs font-medium text-fg-3">Flags</h3>
    <div class="flex flex-col gap-0.5">
      <label
        v-for="entry in values"
        :key="entry.value"
        class="flex h-6 cursor-pointer items-center gap-2 rounded text-[0.8125rem]"
        :class="entry.selected ? 'font-medium text-fg-1' : 'text-fg-2'"
      >
        <input
          type="checkbox"
          class="size-3.5 accent-accent"
          :checked="entry.selected"
          :aria-label="`${entry.label}, ${entry.count} memories`"
          @change="emit('toggle', entry.value as MemoryFlag)"
        >
        <span class="min-w-0 flex-1 truncate">{{ entry.label }}</span>
        <span class="font-mono text-xs tabular-nums text-fg-3">{{ entry.count.toLocaleString("en-US") }}</span>
      </label>
    </div>
  </section>
</template>
