<script setup lang="ts">
import { computed } from "vue"
import MemoryProposedMark from "./MemoryProposedMark.vue"
import type { MemoryRow } from "@/lib/memory-view"

/**
 * The Memory cell (board 20).
 *
 * The board's shape is a title line with the `proposed` chip, then the record id
 * and tags. The remembered text is the title only when the proposed memory
 * contract covers the row; otherwise the id stands in for it and the chip still
 * marks that the text is not in this contract. No further sentence is printed.
 *
 * PII is a live field and renders as a worded chip; tags render as chips because
 * they are the list's recognition aid.
 */
const props = defineProps<{ row: MemoryRow; returnTo: string }>()

const href = computed(() => `/memories/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}`)

const showContent = computed(() => props.row.content?.text != null)
</script>

<template>
  <span class="flex min-w-0 flex-col gap-0.5">
    <template v-if="showContent && row.content">
      <span class="flex min-w-0 items-center gap-1.5">
        <NuxtLink
          :to="href"
          class="truncate text-sm font-medium text-fg-1 underline-offset-3 hover:text-accent-memory hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-memory"
          :title="row.content.text ?? row.id"
        >
          {{ row.content.text }}
        </NuxtLink>
        <MemoryProposedMark />
      </span>
      <span class="flex min-w-0 flex-wrap items-center gap-1">
        <span class="truncate font-mono text-[0.6875rem] leading-4 text-fg-3" :title="row.id">{{ row.shortId }}</span>
        <span
          v-for="tag in row.tags.slice(0, 2)"
          :key="tag"
          class="inline-flex h-4 items-center rounded border border-line bg-raised px-1 font-mono text-[0.625rem] leading-none text-fg-3"
        >#{{ tag }}</span>
      </span>
    </template>

    <template v-else>
      <span class="flex min-w-0 flex-wrap items-center gap-1.5">
        <NuxtLink
          :to="href"
          class="w-fit truncate font-mono text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent-memory hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-memory"
          :title="row.id"
        >
          {{ row.shortId }}
        </NuxtLink>
        <MemoryProposedMark />
        <span
          v-if="row.piiDetected"
          class="inline-flex h-4 items-center rounded border border-warn/50 px-1 font-mono text-[0.625rem] leading-none text-warn"
          :title="row.piiRedacted ? 'PII detected and redacted' : 'PII detected, not redacted'"
        >
          PII<span class="sr-only">{{ row.piiRedacted ? " redacted" : " not redacted" }}</span>
        </span>
        <span
          v-for="tag in row.tags.slice(0, 2)"
          :key="tag"
          class="inline-flex h-4 items-center rounded border border-line bg-raised px-1 font-mono text-[0.625rem] leading-none text-fg-3"
        >#{{ tag }}</span>
      </span>
    </template>
  </span>
</template>
