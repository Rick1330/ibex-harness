<script setup lang="ts">
import { computed } from "vue"
import MemoryProposedMark from "./MemoryProposedMark.vue"
import { shortId } from "@/lib/session-list"
import type { MemoryRow } from "@/lib/memory-view"

/**
 * The Memory cell (board 20; degradation per board 04).
 *
 * Two shapes, chosen by what exists to show — never by what the design drew:
 *
 * - the proposed memory contract covers the row: the remembered text (bold) with
 *   a `proposed` mark so the claim travels with the text, and the classification
 *   beneath it;
 * - otherwise: the record id, the metadata the read actually carries
 *   (`category · source · agent`) and a `Why` line naming the reason. There is no
 *   served route for remembered text, so a live row shows the record and says so.
 *
 * PII is a live field and renders as a worded chip beside the id; tags render as
 * chips because they are the list's recognition aid when there is no text.
 */
const props = defineProps<{ row: MemoryRow; returnTo: string }>()

const href = computed(() => `/memories/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}`)

const showContent = computed(() => props.row.content?.text != null)

const meta = computed(() =>
  [props.row.category, props.row.sourceLabel, props.row.agentSlug ?? shortId(props.row.agentId)].join(" · "),
)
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
        <span class="truncate text-xs leading-4 text-fg-3">{{ meta }}</span>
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

    <template v-else>
      <span class="flex min-w-0 flex-wrap items-center gap-1.5">
        <NuxtLink
          :to="href"
          class="w-fit truncate font-mono text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent-memory hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-memory"
          :title="row.id"
        >
          {{ row.shortId }}
        </NuxtLink>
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
      <span class="truncate text-xs leading-4 text-fg-3" :title="meta">{{ meta }}</span>
      <span
        class="flex min-w-0 items-baseline gap-1 truncate border-t border-dashed border-line-strong pt-0.5 text-[0.6875rem] leading-4 text-fg-3"
        title="Why: memory content is not in this contract (operator.memories.read.v1)"
      >
        <span class="font-medium text-fg-2">Why</span>
        <span class="truncate">· memory content is not in this contract</span>
      </span>
    </template>
  </span>
</template>
