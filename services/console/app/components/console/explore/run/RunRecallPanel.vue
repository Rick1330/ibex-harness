<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { exclusionMeaning, runRecall, type RunRecallRow } from "@/lib/explore-view"
import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"

/**
 * "Recall explainability" (board 13).
 *
 * Retrieval rank against final rank, the composite score the assembler wrote, the
 * candidate's token estimate, and the exclusion code it was given. Memory *text*
 * is never shown: the detail contract carries ids and scores, not content.
 */
const props = defineProps<{ detail: PublicOperatorTraceDetail }>()

const recall = computed(() => runRecall(props.detail))

const TONE = { ok: "ok", warn: "warn", crit: "crit", neutral: "neutral" } as const

const sub = computed(() =>
  recall.value.recalled === 0
    ? "retrieval rank → final rank · no candidates returned"
    : `retrieval rank → final rank · ${formatGovernNumber(recall.value.recalled)} candidates · ${formatGovernNumber(recall.value.packed)} packed`,
)

function recallTokens(row: RunRecallRow): string {
  const tokens = row.tokens
  return tokens === null ? "—" : formatGovernNumber(tokens)
}

const recallColumns: IxTableColumn<never>[] = [
  { key: "final", header: "Final", width: "4rem", value: (row) => (row as RunRecallRow).finalRank ?? "—" },
  { key: "retrieval", header: "Retr.", width: "4rem", value: (row) => (row as RunRecallRow).retrievalRank },
  { key: "category", header: "Category", width: "7rem", value: (row) => (row as RunRecallRow).category ?? "Not recorded" },
  { key: "memory", header: "Memory", width: "7.5rem", value: (row) => (row as RunRecallRow).shortId },
  { key: "score", header: "Composite score", value: (row) => (row as RunRecallRow).scoreLabel },
  { key: "tokens", header: "Tokens", width: "4rem", align: "right", value: (row) => recallTokens(row as RunRecallRow) },
  { key: "outcome", header: "Outcome", width: "6.5rem", value: (row) => (row as RunRecallRow).outcomeLabel },
  { key: "why", header: "Why", width: "8rem", value: (row) => (row as RunRecallRow).why },
]

function recallKey(row: never): string {
  return (row as RunRecallRow).id
}
</script>

<template>
  <IxPanel title="Recall explainability" :sub="sub" flush>
    <template #actions>
      <span v-if="recall.scoreSchema" class="font-mono text-[0.6875rem] text-fg-3" :title="detail.score_schema_note ?? ''">
        {{ recall.scoreSchema }}
      </span>
    </template>

    <div v-if="recall.rows.length > 0" class="min-w-0">
      <IxDataTable
        :columns="recallColumns"
        :rows="recall.rows"
        label="Retrieval candidates"
        :row-key="recallKey"
        title-key="memory"
      >
        <template #cell-final="{ row }">
          <span class="font-mono text-xs">{{ (row as RunRecallRow).finalRank ?? "—" }}</span>
        </template>
        <template #cell-retrieval="{ row }">
          <span class="font-mono text-xs text-fg-3">{{ (row as RunRecallRow).retrievalRank }}</span>
        </template>
        <template #cell-category="{ row }">
          <span class="text-xs text-fg-2">{{ (row as RunRecallRow).category ?? "Not recorded" }}</span>
        </template>
        <template #cell-memory="{ row }">
          <NuxtLink
            :to="`/memories/${encodeURIComponent((row as RunRecallRow).memoryId)}`"
            class="ix-link font-mono text-xs"
            :title="(row as RunRecallRow).memoryId"
          >
            {{ (row as RunRecallRow).shortId }}
          </NuxtLink>
        </template>
        <template #cell-score="{ row }">
          <span class="flex items-center gap-2">
            <span class="score-bar" aria-hidden="true"><i :style="{ width: `${Math.round((row as RunRecallRow).scoreShare * 100)}%` }" /></span>
            <span class="font-mono text-xs tabular-nums">{{ (row as RunRecallRow).scoreLabel }}</span>
          </span>
        </template>
        <template #cell-tokens="{ row }">
          <span class="font-mono text-xs tabular-nums">{{ recallTokens(row as RunRecallRow) }}</span>
        </template>
        <template #cell-outcome="{ row }">
          <IxBadge :tone="TONE[(row as RunRecallRow).outcomeTone]" :title="exclusionMeaning((row as RunRecallRow).exclusion)">
            {{ (row as RunRecallRow).outcomeLabel }}
          </IxBadge>
        </template>
        <template #cell-why="{ row }">
          <span class="text-xs text-fg-3" :title="exclusionMeaning((row as RunRecallRow).exclusion)">
            {{ (row as RunRecallRow).why }}
          </span>
        </template>
      </IxDataTable>
    </div>

    <div v-else class="px-4 py-3">
      <IxNotExposed
        label="Retrieval candidates"
        reason="the contract returned no candidate rows for this run"
        source="operator.trace-detail.v1.candidates"
      />
    </div>

    <div class="flex flex-col gap-2 border-t border-line-subtle px-4 py-3">
      <span class="font-mono text-[0.6875rem] text-fg-3">
        packed {{ formatGovernNumber(recall.packed) }} · excluded {{ formatGovernNumber(recall.excluded) }} ·
        recalled {{ formatGovernNumber(recall.recalled) }}
      </span>
      <IxNotExposed label="Token budget" source="operator.trace-detail.v1.assembly" />
    </div>
  </IxPanel>
</template>

<style scoped>
.score-bar {
  display: inline-block;
  width: 5rem;
  height: 4px;
  flex: none;
  border-radius: 2px;
  background: var(--ix-raised);
}

.score-bar > i {
  display: block;
  height: 100%;
  border-radius: 2px;
  background: var(--ix-viz-1);
}
</style>
