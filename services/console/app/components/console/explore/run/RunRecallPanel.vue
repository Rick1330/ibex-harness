<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { EXCLUSION_LABELS, exclusionMeaning, runRecall } from "@/lib/explore-view"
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
</script>

<template>
  <IxPanel title="Recall explainability" :sub="sub" flush>
    <template #actions>
      <span v-if="recall.scoreSchema" class="font-mono text-[0.6875rem] text-fg-3" :title="detail.score_schema_note ?? ''">
        {{ recall.scoreSchema }}
      </span>
    </template>

    <div v-if="recall.rows.length > 0" class="ix-scroll min-w-0 overflow-auto">
      <table class="recall-table w-full min-w-[52rem] table-fixed border-separate border-spacing-0">
        <caption class="sr-only">
          Retrieval candidates with the rank the retriever gave, the rank they finished at, the composite score, the
          token estimate and the assembler's exclusion code. Nothing here is a quality judgement.
        </caption>
        <colgroup>
          <col class="w-[4rem]">
          <col class="w-[4rem]">
          <col class="w-[7rem]">
          <col class="w-[7.5rem]">
          <col>
          <col class="w-[4rem]">
          <col class="w-[6.5rem]">
          <col class="w-[8rem]">
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Final</th>
            <th scope="col">Retr.</th>
            <th scope="col">Category</th>
            <th scope="col">Memory</th>
            <th scope="col">Composite score</th>
            <th scope="col" data-align="right">Tokens</th>
            <th scope="col">Outcome</th>
            <th scope="col">Why</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in recall.rows" :key="row.id">
            <td class="font-mono text-xs">{{ row.finalRank ?? "—" }}</td>
            <td class="font-mono text-xs text-fg-3">{{ row.retrievalRank }}</td>
            <td class="text-xs text-fg-2">{{ row.category ?? "Not recorded" }}</td>
            <td class="font-mono text-xs">
              <NuxtLink :to="`/memories/${encodeURIComponent(row.memoryId)}`" class="ix-link" :title="row.memoryId">
                {{ row.shortId }}
              </NuxtLink>
            </td>
            <td>
              <span class="flex items-center gap-2">
                <span class="score-bar" aria-hidden="true"><i :style="{ width: `${Math.round(row.scoreShare * 100)}%` }" /></span>
                <span class="font-mono text-xs tabular-nums">{{ row.scoreLabel }}</span>
              </span>
            </td>
            <td class="font-mono text-xs tabular-nums" data-align="right">
              {{ row.tokens === null ? "—" : formatGovernNumber(row.tokens) }}
            </td>
            <td>
              <IxBadge :tone="TONE[row.outcomeTone]" :title="exclusionMeaning(row.exclusion)">{{ row.outcomeLabel }}</IxBadge>
            </td>
            <td class="text-xs text-fg-3" :title="exclusionMeaning(row.exclusion)">{{ row.why }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-else class="px-4 py-3">
      <IxNotExposed
        label="Retrieval candidates"
        reason="the contract returned no candidate rows for this run"
        source="operator.trace-detail.v1.candidates"
      />
    </div>

    <div class="flex flex-col gap-2 border-t border-line-subtle px-4 py-3">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-fg-2">
        <span>Outcomes on this run</span>
        <span class="font-mono text-[0.6875rem] text-fg-3">
          packed {{ formatGovernNumber(recall.packed) }} · excluded {{ formatGovernNumber(recall.excluded) }} ·
          recalled {{ formatGovernNumber(recall.recalled) }}
        </span>
      </div>
      <ul class="flex flex-wrap items-center gap-3 text-[0.6875rem] text-fg-3">
        <li v-for="(label, code) in EXCLUSION_LABELS" :key="code" class="flex items-center gap-1.5">
          <span class="font-mono">{{ code }}</span>
          {{ label }}
        </li>
      </ul>
      <IxNotExposed
        label="Token budget"
        reason="assembly carries stage timings and a candidate count, not the packed token total"
        source="operator.trace-detail.v1.assembly"
      />
    </div>
  </IxPanel>
</template>

<style scoped>
.recall-table {
  font-size: 0.84375rem;
}

.recall-table thead th {
  position: sticky;
  top: 0;
  z-index: 1;
  height: var(--ix-table-header-height);
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.5rem;
  background: var(--ix-surface);
  color: var(--ix-fg-3);
  font-size: 0.75rem;
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}

.recall-table tbody td {
  height: var(--ix-table-row-height);
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.5rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

.recall-table tbody tr:last-child td {
  border-bottom: 0;
}

.recall-table tbody td[data-align="right"],
.recall-table thead th[data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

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
