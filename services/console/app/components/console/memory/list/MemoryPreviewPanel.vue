<script setup lang="ts">
import { computed } from "vue"
import { ArrowDown, ArrowUpRight } from "@lucide/vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import LiveMemoryStatusPill from "@/components/console/memory/live/LiveMemoryStatusPill.vue"
import MemoryNotExposedChip from "./MemoryNotExposedChip.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { MEMORY_CATEGORY_LABELS, MEMORY_SOURCE_LABELS, MEMORY_VISIBILITY_LABELS } from "@/lib/memory-list"
import type { MemoryRow } from "@/lib/memory-view"

/**
 * The Preview panel (board 20, 470px).
 *
 * Everything it shows is either the live metadata row (status, id, category,
 * source, confidence, retrieval count, created, visibility, content tokens) or the
 * proposed memory contract (remembered text and recent retrievals). It never
 * invents a value: a row the proposed contract does not cover says which level of
 * the recognition ladder is missing instead of showing a skeleton that looks like
 * content.
 *
 * The preview sits under the table below 2xl and beside it at 2xl, so the live
 * metadata stays reachable at every width rather than only on a wide monitor.
 */
const props = defineProps<{ row: MemoryRow | null; returnTo: string }>()

const href = computed(() =>
  props.row ? `/memories/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}` : "#",
)

const content = computed(() => props.row?.content ?? null)

const title = computed(() => {
  if (!props.row) return ""
  return content.value?.text ?? `Memory ${props.row.shortId}`
})

const metadata = computed<{ label: string; value: string; mono?: boolean }[]>(() => {
  const row = props.row
  if (!row) return []
  return [
    { label: "Agent", value: row.agentName ?? row.agentSlug ?? row.agentId, mono: !row.agentName },
    { label: "Category", value: MEMORY_CATEGORY_LABELS[row.category] },
    { label: "Source", value: MEMORY_SOURCE_LABELS[row.source] },
    { label: "Confidence", value: row.confidenceLabel, mono: true },
    { label: "Retrieved", value: formatGovernNumber(row.retrievalCount), mono: true },
    { label: "Last retrieved", value: row.lastRetrievedAt ? row.lastRetrievedLabel : "Never", mono: true },
    { label: "Created", value: row.createdAtLabel, mono: true },
    { label: "Visibility", value: MEMORY_VISIBILITY_LABELS[row.visibility] },
    { label: "Content tokens", value: formatGovernNumber(row.contentTokens), mono: true },
  ]
})

const recentRetrievals = computed(() => (content.value?.retrievals ?? []).slice(0, 3))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-3">
    <template v-if="row">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex min-w-0 items-center gap-2">
          <LiveMemoryStatusPill :status="row.status" />
          <span class="truncate font-mono text-xs text-fg-3" :title="row.id">{{ row.shortId }}</span>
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

      <h3 class="text-base leading-6 font-semibold text-fg-1 text-pretty">{{ title }}</h3>

      <div class="flex flex-wrap items-center gap-1.5 text-xs text-fg-2">
        <span class="rounded-md border border-line bg-raised px-1.5 py-0.5 font-mono text-[0.6875rem]">
          {{ MEMORY_SOURCE_LABELS[row.source] }} · {{ formatGovernNumber(row.retrievalCount) }} retrievals
        </span>
        <span
          v-if="row.piiDetected"
          class="rounded-md border border-warn/50 px-1.5 py-0.5 font-mono text-[0.6875rem] text-warn"
        >
          PII · {{ row.piiRedacted ? "redacted" : "not redacted" }}
        </span>
        <span
          v-if="row.pinned"
          class="rounded-md border border-line bg-raised px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-3"
        >pinned</span>
        <span
          v-for="tag in row.tags.slice(0, 4)"
          :key="tag"
          class="rounded-md border border-line bg-raised px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-3"
        >#{{ tag }}</span>
      </div>

      <div class="flex items-center justify-between gap-2">
        <span class="text-xs text-fg-3">Remembered text</span>
        <IxProposedChip subject="memory content" />
      </div>

      <div v-if="content && content.text" class="flex flex-col gap-1.5">
        <p class="rounded-[10px] border border-line border-l-2 border-l-memory bg-surface px-3 py-2 text-sm leading-5 text-fg-1">
          {{ content.text }}
        </p>
        <p v-if="content.redactionNote" class="text-[0.6875rem] leading-4 text-fg-3">{{ content.redactionNote }}</p>
        <IxSourceLabel source="v2-contracts/memory" title="Proposed memory contract; no route serves it yet" />
      </div>

      <div v-else class="flex flex-col gap-2">
        <IxNotExposed label="Remembered text" reason="not in this contract" source="operator.memories.read.v1" />
        <p class="text-[0.6875rem] leading-4 text-fg-3">
          Why · memory content is not in this contract. The metadata below is the record the read returned; no text is
          substituted.
        </p>
      </div>

      <div class="border-t border-line-subtle pt-2">
        <IxKv :items="metadata" label="Memory metadata" />
      </div>

      <div class="flex items-center justify-between gap-2 border-t border-line-subtle pt-2.5">
        <span class="text-xs text-fg-3">Extracted from</span>
        <span class="font-mono text-[0.6875rem] text-fg-2">{{ row.extractedFrom }}</span>
      </div>

      <div class="flex items-center justify-between gap-2 border-t border-line-subtle pt-2.5">
        <span class="text-xs text-fg-3">Recent retrievals</span>
        <IxProposedChip subject="retrieval list" />
      </div>

      <div v-if="recentRetrievals.length > 0" class="flex flex-col gap-1">
        <div
          v-for="retrieval in recentRetrievals"
          :key="retrieval.retrieval_id"
          class="flex items-center gap-2 text-xs text-fg-2"
        >
          <ArrowDown :size="14" :stroke-width="1.9" class="shrink-0 text-memory" aria-hidden="true" />
          <span class="min-w-0 flex-1 truncate font-mono text-[0.6875rem] text-fg-3">
            T{{ retrieval.turn_index + 1 }} · {{ retrieval.session_id.slice(0, 8) }}
          </span>
          <span class="shrink-0 font-mono text-[0.6875rem] text-fg-3">
            score {{ retrieval.score.toFixed(2) }} · {{ retrieval.injected ? "packed" : "no budget" }}
          </span>
        </div>
      </div>

      <div v-else class="flex flex-col gap-2">
        <MemoryNotExposedChip
          label="retrievals"
          reason="not in this contract"
          source="operator.memories.read.v1"
        />
        <p class="text-[0.6875rem] leading-4 text-fg-3">
          The read carries the retrieval count, not the list of sessions that used this memory.
        </p>
      </div>
    </template>

    <div v-else class="flex flex-col items-start gap-1 py-6">
      <p class="text-sm font-medium text-fg-1">Select a memory</p>
      <p class="text-xs leading-5 text-fg-3">
        Move with <kbd class="font-mono">j</kbd> and <kbd class="font-mono">k</kbd>, open with
        <kbd class="font-mono">Enter</kbd>.
      </p>
    </div>
  </div>
</template>
