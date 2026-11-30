<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxChip from "@/components/ix/IxChip.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import {
  COMPLETENESS_MEANING,
  EXPLORE_TRACE_DETAIL_CONTRACT,
  PUBLICATION_LABELS,
  PUBLICATION_MEANING,
  type ExploreRunRow,
} from "@/lib/explore-view"

/**
 * The Explore preview (board 12, right column).
 *
 * Master-detail without leaving the list: the selected row's own fields, then what
 * the run page will read. The span timeline is *not* on the list contract, so it
 * is declared not exposed here with the contract it needs instead of drawn from a
 * proposed payload under a live run id.
 */
const props = defineProps<{ row: ExploreRunRow | null; returnTo: string }>()

const TONE = { ok: "ok", warn: "warn", info: "info", memory: "memory", crit: "crit", neutral: "neutral" } as const

const detailHref = computed(() =>
  props.row ? `/explore/r/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}` : null,
)

const facts = computed(() => {
  const row = props.row
  if (!row) return []
  return [
    { label: "Agent", value: row.agentName ?? (row.agentId ? `${row.agentId.slice(0, 8)} · not in this agent page` : "No agent recorded") },
    { label: "Status", value: row.errorCode ? `${row.statusLabel} · ${row.errorCode}` : row.statusLabel },
    { label: "Duration", value: row.durationLabel },
    { label: "Evidence", value: row.completenessLabel },
    { label: "Publication", value: PUBLICATION_LABELS[row.publication] },
    { label: "Started", value: formatGovernStamp(row.startedAt) },
    { label: "Trace", value: row.traceId },
    { label: "Request", value: row.requestId },
  ]
})
</script>

<template>
  <div v-if="row" class="flex min-w-0 flex-col gap-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex min-w-0 items-center gap-2">
        <span class="font-mono text-[0.9375rem] text-fg-1">{{ row.shortId }}</span>
        <IxBadge :tone="row.status === 'error' ? 'crit' : 'ok'">{{ row.statusLabel }}</IxBadge>
        <IxBadge :tone="TONE[row.completenessTone]" :title="COMPLETENESS_MEANING[row.completeness]">
          {{ row.completenessLabel }}
        </IxBadge>
      </div>
      <NuxtLink v-if="detailHref" :to="detailHref" class="ix-button-secondary inline-flex h-7 items-center gap-1 px-2 text-xs">
        Open run
        <ArrowUpRight :size="12" :stroke-width="1.9" aria-hidden="true" />
      </NuxtLink>
    </div>

    <div>
      <p class="mb-1.5 text-xs text-fg-3">Timeline</p>
      <div class="rounded-md border border-dashed border-line-strong px-2.5 py-1.5" role="note">
        <p class="text-[0.6875rem] leading-4 text-fg-2">
          Span timeline <span class="text-fg-3">not exposed</span>
        </p>
        <p class="text-[0.625rem] leading-4 text-fg-3">The list contract carries no spans; the run page reads them.</p>
        <p class="truncate font-mono text-[0.625rem] leading-4 text-fg-3">{{ EXPLORE_TRACE_DETAIL_CONTRACT }}</p>
      </div>
    </div>

    <dl class="flex flex-col">
      <div v-for="fact in facts" :key="fact.label" class="flex items-baseline gap-3 border-b border-line-subtle py-1.5 last:border-0">
        <dt class="w-24 shrink-0 text-xs text-fg-3">{{ fact.label }}</dt>
        <dd class="min-w-0 truncate font-mono text-xs text-fg-2" :title="fact.value">{{ fact.value }}</dd>
      </div>
    </dl>

    <div class="flex flex-wrap items-center gap-1.5">
      <IxChip v-if="row.agentId" as="span" mono :title="row.agentId">agent {{ row.agentId.slice(0, 8) }}</IxChip>
      <span class="text-[0.6875rem] leading-4 text-fg-3">
        {{ PUBLICATION_MEANING[row.publication] }}
      </span>
    </div>
  </div>

  <p v-else class="text-xs leading-5 text-fg-3">
    Select a run to preview it. The preview reads the row that was already loaded: it issues no second request and holds
    no content.
  </p>
</template>
