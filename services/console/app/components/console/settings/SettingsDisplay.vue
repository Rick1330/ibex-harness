<script setup lang="ts">
import type { SettingsDisplayRow } from "@/lib/settings-detail"

/**
 * The Display panel (board 40): one row per preference, the options the board
 * draws as chips with the effective one marked. A chip is a readout, not a
 * control: this surface has no write contract and the theme toggle lives in the top bar.
 */
defineProps<{ rows: SettingsDisplayRow[] }>()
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
      </span>
    </div>
  </div>
</template>
