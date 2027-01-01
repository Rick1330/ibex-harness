<script setup lang="ts">
import type { SettingsDisplayRow } from "@/lib/settings-detail"

/**
 * The Display panel (board 40): one row per preference.
 *
 * The Theme, time zone, range and content rows are read-only chips: this
 * surface has no data-write contract and the theme toggle lives in the top bar.
 * Density is the one browser-local preference: a labelled `Compact display`
 * checkbox bound to `useCompactDisplay`, which only changes local presentation
 * and stores `ibex-density` in this browser. It writes no server state and does
 * not change the read-only boundary of any data route.
 */
defineProps<{ rows: SettingsDisplayRow[]; compact: boolean }>()
const emit = defineEmits<{ "update:compact": [compact: boolean] }>()

function onCompactChange(event: Event): void {
  emit("update:compact", (event.target as HTMLInputElement).checked)
}
</script>

<template>
  <div class="flex flex-col">
    <div
      v-for="row in rows"
      :key="row.label"
      class="flex min-h-8 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line-subtle py-1 last:border-b-0"
    >
      <span class="min-w-0 text-[0.84375rem] text-fg-3">{{ row.label }}</span>
      <span class="flex flex-wrap items-center gap-2">
        <label
          v-if="row.label === 'Density'"
          class="inline-flex h-6 cursor-pointer items-center gap-1.5 text-xs text-fg-2"
        >
          <input
            type="checkbox"
            class="size-4 accent-accent"
            :checked="compact"
            @change="onCompactChange"
          >
          Compact display
        </label>
        <template v-else>
          <span
            v-for="option in row.options"
            :key="option"
            class="inline-flex h-6 items-center rounded-md border px-2.5 text-xs whitespace-nowrap"
            :class="
              option === row.value
                ? 'border-accent bg-accent-tint text-fg-1'
                : 'border-line bg-raised text-fg-2'
            "
          >
            {{ option }}
          </span>
        </template>
      </span>
    </div>
  </div>
</template>
