<script setup lang="ts">
import { computed } from "vue"

/**
 * A labelled count bar list (board 26 `Memories by category`, board 29
 * `Sessions by version`).
 *
 * The bar length is proportional to the largest value in the list, and the number
 * is always printed, so the shape is a reading aid rather than the signal.
 */
const props = withDefaults(
  defineProps<{
    items: { label: string; value: number; tone?: string }[]
    label: string
    emptyLabel?: string
  }>(),
  { emptyLabel: "No rows" },
)

const peak = computed(() => Math.max(1, ...props.items.map((item) => item.value)))
</script>

<template>
  <ul v-if="items.length > 0" class="flex w-full flex-col gap-1" :aria-label="label">
    <li v-for="item in items" :key="item.label" class="flex w-full items-center gap-3">
      <span class="w-24 shrink-0 truncate text-xs text-fg-2" :title="item.label">{{ item.label }}</span>
      <span class="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-raised" aria-hidden="true">
        <span
          class="block h-full rounded-full"
          :style="{ width: `${(item.value / peak) * 100}%`, background: item.tone ?? 'var(--ix-viz-1)' }"
        />
      </span>
      <span class="w-14 shrink-0 text-right font-mono text-xs tabular-nums text-fg-2">{{ item.value }}</span>
    </li>
  </ul>
  <p v-else class="text-xs text-fg-3">{{ emptyLabel }}</p>
</template>
