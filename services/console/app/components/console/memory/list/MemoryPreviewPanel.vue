<script setup lang="ts">
import { computed } from "vue"
import { ArrowDown, ArrowUpRight } from "@lucide/vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import LiveMemoryStatusPill from "@/components/console/memory/live/LiveMemoryStatusPill.vue"
import MemoryNotExposedChip from "./MemoryNotExposedChip.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import {
  MEMORY_VISIBILITY_LABELS,
  memorySessionHref,
  memoryStatusExplanation,
} from "@/lib/memory-list"
import type { MemoryRow } from "@/lib/memory-view"

/**
 * The Preview panel (board 20, 470px).
 *
 * The board's order: category and status with an `Open` action, the remembered
 * text as the title, tags and id, `Extracted from`, then five key/value rows and
 * the recent retrievals. Text and retrievals come from the proposed memory
 * contract and carry its chip; everything else is the live metadata row. A value
 * the contract does not carry renders the dashed not-exposed marker instead of a
 * plausible number.
 */
const props = defineProps<{ row: MemoryRow | null; returnTo: string }>()

const href = computed(() =>
  props.row ? `/memories/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}` : "#",
)

const content = computed(() => props.row?.content ?? null)
const sessionHref = computed(() => memorySessionHref(props.row?.sessionId ?? null))
const statusExplanation = computed(() => (props.row ? memoryStatusExplanation(props.row.status) : ""))

const title = computed(() => {
  if (!props.row) return ""
  return content.value?.text ?? `Memory ${props.row.shortId}`
})

const retrieved = computed(() => {
  const row = props.row
  if (!row) return ""
  const count = `${formatGovernNumber(row.retrievalCount)} ${row.retrievalCount === 1 ? "time" : "times"}`
  return row.lastRetrievedAt ? `${count} · last ${row.lastRetrievedLabel}` : count
})

const metadata = computed<{ label: string; value: string; mono?: boolean }[]>(() => {
  const row = props.row
  if (!row) return []
  return [
    { label: "Agent", value: row.agentName ?? row.agentSlug ?? row.agentId, mono: !row.agentName },
    { label: "Confidence", value: row.confidenceLabel, mono: true },
    { label: "Retrieved", value: retrieved.value, mono: true },
    { label: "Created", value: row.createdAtLabel, mono: true },
    { label: "Visibility", value: MEMORY_VISIBILITY_LABELS[row.visibility] },
  ]
})

const recentRetrievals = computed(() => (content.value?.retrievals ?? []).slice(0, 3))
</script>

<template>
  <div data-memory-preview class="flex min-w-0 flex-col gap-3">
    <template v-if="row">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex min-w-0 items-center gap-2">
          <span class="rounded-md border border-line bg-raised px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-2">
            {{ row.category }}
          </span>
          <LiveMemoryStatusPill :status="row.status" />
        </div>
        <NuxtLink
          :to="href"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          aria-label="Open this memory"
        >
          Open
          <ArrowUpRight :size="13" :stroke-width="2" aria-hidden="true" />
        </NuxtLink>
      </div>

      <p
        class="text-xs leading-5 text-fg-3"
        data-memory-status-explanation
        :data-memory-status="row.status"
      >
        {{ statusExplanation }}
      </p>

      <h3 class="text-[1.125rem] leading-6 font-semibold text-memory text-pretty">
        <template v-if="content?.text">“{{ content.text }}”</template>
        <template v-else>{{ title }}</template>
        <IxProposedChip subject="memory content" class="ml-1.5 align-middle" />
      </h3>

      <div class="flex flex-wrap items-center gap-1.5 font-mono text-[0.6875rem] text-fg-3">
        <span v-for="tag in row.tags.slice(0, 4)" :key="tag">#{{ tag }}</span>
        <span :title="row.id">{{ row.shortId }}</span>
      </div>

      <div class="flex flex-col gap-1">
        <span class="text-xs text-fg-3">Extracted from</span>
        <NuxtLink
          v-if="sessionHref"
          :to="sessionHref"
          class="rounded-md border-l-2 border-memory bg-raised px-3 py-1.5 font-mono text-[0.8125rem] leading-5 text-fg-2 underline-offset-2 hover:text-fg-1 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          {{ row.extractedFrom }}
        </NuxtLink>
        <span
          v-else
          class="rounded-md border-l-2 border-memory bg-raised px-3 py-1.5 font-mono text-[0.8125rem] leading-5 text-fg-2"
        >
          {{ row.extractedFrom }}
        </span>
      </div>

      <dl class="flex flex-col">
        <div
          v-for="item in metadata"
          :key="item.label"
          class="flex items-center justify-between gap-3 border-b border-line-subtle py-1.5 last:border-b-0"
        >
          <dt class="text-xs text-fg-3">{{ item.label }}</dt>
          <dd class="min-w-0 truncate text-xs text-fg-1" :class="{ 'font-mono tabular-nums': item.mono }">{{ item.value }}</dd>
        </div>
      </dl>

      <div class="mt-1 flex items-center justify-between gap-2 border-t border-line-subtle pt-2.5">
        <span class="text-xs text-fg-3">Recent retrievals</span>
        <IxProposedChip subject="retrieval list" />
      </div>

      <div v-if="recentRetrievals.length > 0" class="flex flex-col">
        <div
          v-for="retrieval in recentRetrievals"
          :key="retrieval.retrieval_id"
          class="flex h-7 items-center gap-2 text-[0.8125rem] text-fg-2"
        >
          <ArrowDown :size="14" :stroke-width="1.9" class="shrink-0 text-memory" aria-hidden="true" />
          <span class="min-w-0 flex-1 truncate font-mono text-[0.6875rem] text-fg-3">
            T{{ retrieval.turn_index + 1 }} · {{ retrieval.session_id.slice(0, 8) }}
          </span>
          <span class="shrink-0 font-mono text-[0.6875rem] text-fg-3">{{ retrieval.score.toFixed(2) }}</span>
        </div>
      </div>

      <MemoryNotExposedChip
        v-else
        label="retrievals"
        reason="not in this contract"
        source="operator.memories.read.v1"
      />
    </template>

    <p v-else class="py-6 text-sm font-medium text-fg-1">Select a memory</p>
  </div>
</template>
