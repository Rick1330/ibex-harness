<script setup lang="ts">
import { computed } from "vue"
import type { SessionLatencyBucket } from "@/lib/session-view"

/**
 * The Latency facet (board 14 `Latency 0.8 s – 41 s`).
 *
 * The board draws one bar with a highlighted span. That bar is a range *picture*
 * with no control in it, so this renders the same idea as something operable: a
 * distribution of the three buckets that exist on the page, then a checkbox per
 * bucket. Counts are per loaded page, like every other facet here.
 */
const props = defineProps<{
  rangeLabel: string
  values: { value: SessionLatencyBucket; label: string; count: number; selected: boolean }[]
}>()

const emit = defineEmits<{ toggle: [bucket: SessionLatencyBucket] }>()

const total = computed(() => props.values.reduce((sum, entry) => sum + entry.count, 0))
</script>

<template>
  <section class="flex flex-col gap-2" aria-labelledby="session-latency-facet">
    <div class="flex items-center justify-between">
      <h3 id="session-latency-facet" class="text-xs font-medium text-fg-3">Latency</h3>
      <span class="font-mono text-[0.6875rem] text-fg-3">{{ rangeLabel }}</span>
    </div>

    <div class="flex h-2 overflow-hidden rounded bg-raised" aria-hidden="true">
      <span
        v-for="entry in values"
        :key="entry.value"
        class="h-full"
        :class="entry.selected ? 'bg-fg-1' : 'bg-fg-off'"
        :style="{ width: total > 0 ? `${(entry.count / total) * 100}%` : '0%' }"
      />
    </div>

    <fieldset class="flex flex-col gap-0.5">
      <legend class="sr-only">Latency</legend>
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
          :aria-label="`${entry.label}, ${entry.count} sessions`"
          @change="emit('toggle', entry.value)"
        >
        <span class="min-w-0 flex-1 truncate">{{ entry.label }}</span>
        <span class="font-mono text-xs tabular-nums text-fg-3">{{ entry.count.toLocaleString("en-US") }}</span>
      </label>
    </fieldset>
  </section>
</template>
