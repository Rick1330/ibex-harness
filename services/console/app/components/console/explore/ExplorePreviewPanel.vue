<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import {
  COMPLETENESS_MEANING,
  EXPLORE_TRACE_DETAIL_CONTRACT,
  type ExploreRunRow,
} from "@/lib/explore-view"

/**
 * The Explore preview (board 12, right column).
 *
 * The board shows the selected run's identity, a Timeline, five key/value rows
 * and one dashed row for completion. The list contract carries no spans, model,
 * directive or recall fields, so those rows keep the board's position and the
 * not-exposed marker instead of a value. Memory and completion text are outside
 * this contract, so completion is a marker too.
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
    { label: "Agent", value: row.agentName ?? (row.agentId ? row.agentId.slice(0, 8) : "—"), exposed: Boolean(row.agentName || row.agentId) },
    { label: "Model", value: "not exposed", exposed: false },
    { label: "Directive", value: "not exposed", exposed: false },
    { label: "Recalled", value: "not exposed", exposed: false },
    { label: "Started", value: formatGovernStamp(row.startedAt), exposed: true },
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
      <IxNotExposed label="Timeline" source="operator.trace-detail.v1" />
    </div>

    <dl class="flex flex-col">
      <div v-for="fact in facts" :key="fact.label" class="flex items-baseline gap-3 border-b border-line-subtle py-1.5 last:border-0">
        <dt class="w-24 shrink-0 text-xs text-fg-3">{{ fact.label }}</dt>
        <dd class="min-w-0 truncate font-mono text-xs" :class="fact.exposed ? 'text-fg-2' : 'text-fg-3'" :title="fact.value">
          {{ fact.value }}
        </dd>
      </div>
    </dl>

    <IxNotExposed label="Completion" :source="EXPLORE_TRACE_DETAIL_CONTRACT" />
  </div>

  <p v-else class="text-xs leading-5 text-fg-3">No run selected</p>
</template>
