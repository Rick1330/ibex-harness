<script setup lang="ts">
import { computed } from "vue"
import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import GovernCopyId from "@/components/console/govern/primitives/GovernCopyId.vue"
import GovernPendingData from "@/components/console/govern/primitives/GovernPendingData.vue"
import { formatNumber } from "@/lib/format"
import { formatGovernNumber } from "@/lib/govern-format"
import { EXPLORE_TRACE_DETAIL_CONTRACT, exclusionClass, exclusionLabel, exclusionMeaning } from "@/lib/explore-view"
import { buildAssemblyStageRows, type AssemblyStageRow } from "@/lib/explore-assembly"

const props = defineProps<{ detail: PublicOperatorTraceDetail }>()

type CandidateRow = PublicOperatorTraceDetail["candidates"][number]

const assembly = computed(() => props.detail.assembly)
const candidates = computed(() => props.detail.candidates)
const directive = computed(() => props.detail.directive)

const stageRows = computed<AssemblyStageRow[]>(() => buildAssemblyStageRows(assembly.value))

const stageColumns: IxTableColumn<never>[] = [
  { key: "stage", header: "Stage", value: (row) => (row as AssemblyStageRow).label },
  { key: "recorded", header: "Recorded", align: "right", value: (row) => (row as AssemblyStageRow).recorded },
  { key: "share", header: "Share of reported total", align: "right", value: (row) => (row as AssemblyStageRow).share },
]

function stageKey(row: never): string {
  return (row as AssemblyStageRow).key
}

const rankedCandidates = computed(() =>
  [...candidates.value].sort((left, right) => {
    const leftRank = left.final_rank ?? Number.MAX_SAFE_INTEGER
    const rightRank = right.final_rank ?? Number.MAX_SAFE_INTEGER
    if (leftRank !== rightRank) return leftRank - rightRank
    return left.retrieval_rank - right.retrieval_rank
  }),
)

/** `included` is the assembler's own code for "this candidate was packed"; anything else was left out. */
const notPackedCount = computed(() => candidates.value.filter((candidate) => candidate.exclusion !== "included").length)

function candidateFinal(candidate: CandidateRow): string {
  return candidate.final_rank === null ? "Not packed" : formatNumber(candidate.final_rank)
}

function candidateMovement(candidate: CandidateRow): string {
  if (candidate.delta_rank === null) return "—"
  return candidate.delta_rank > 0 ? `+${candidate.delta_rank}` : String(candidate.delta_rank)
}

function candidateMovementClass(candidate: CandidateRow): string {
  if (candidate.delta_rank === null) return "text-fg-3"
  if (candidate.delta_rank > 0) return "text-ok"
  if (candidate.delta_rank < 0) return "text-warn"
  return "text-fg-2"
}

function candidateTokens(candidate: CandidateRow): string {
  return candidate.token_estimate === null ? "—" : formatNumber(candidate.token_estimate)
}

function candidateTokensTitle(candidate: CandidateRow): string {
  return candidate.token_estimate === null
    ? "No token estimate was recorded for this candidate"
    : "Estimated tokens this candidate would have occupied"
}

function candidateExclusionTitle(candidate: CandidateRow): string {
  return `${candidate.exclusion} · ${exclusionMeaning(candidate.exclusion)}`
}

function candidateScore(candidate: CandidateRow): string {
  return candidate.composite_score === null ? "Not recorded" : candidate.composite_score.toFixed(3)
}

function candidateScoreTitle(candidate: CandidateRow): string {
  return `${candidate.score_schema}${candidate.composite_score === null ? " · no score value returned" : ""}`
}

const candidateColumns: IxTableColumn<never>[] = [
  { key: "memory", header: "Memory id", value: (row) => (row as CandidateRow).memory_id },
  { key: "retrieved", header: "Retrieved at", align: "right", value: (row) => formatNumber((row as CandidateRow).retrieval_rank) },
  { key: "final", header: "Final rank", align: "right", value: (row) => candidateFinal(row as CandidateRow) },
  { key: "movement", header: "Movement", align: "right", value: (row) => candidateMovement(row as CandidateRow) },
  { key: "category", header: "Category", value: (row) => (row as CandidateRow).category ?? "Not recorded" },
  { key: "tokens", header: "Tokens", align: "right", value: (row) => candidateTokens(row as CandidateRow) },
  { key: "exclusion", header: "Exclusion", value: (row) => exclusionLabel((row as CandidateRow).exclusion) },
  { key: "score", header: "Score", align: "right", value: (row) => candidateScore(row as CandidateRow) },
]

function candidateKey(row: never): string {
  return (row as CandidateRow).memory_id
}
</script>

<template>
  <section class="flex min-w-0 flex-col gap-3" aria-label="Context assembly">
    <!-- Assembly timings -->
    <div class="min-w-0">
      <div v-if="assembly && stageRows.length" class="min-w-0 overflow-hidden rounded-lg border border-line-subtle bg-surface">
        <IxDataTable
          :columns="stageColumns"
          :rows="stageRows"
          label="Assembly stage timings table"
          :row-key="stageKey"
        >
          <template #cell-stage="{ row }">
            <span
              class="text-xs"
              :class="(row as AssemblyStageRow).total ? 'text-fg-2' : 'text-fg-1'"
              :title="(row as AssemblyStageRow).meaning"
            >
              {{ (row as AssemblyStageRow).label }}
            </span>
          </template>
          <template #cell-recorded="{ row }">
            <span class="font-mono text-xs text-fg-1 tabular-nums">{{ (row as AssemblyStageRow).recorded }}</span>
          </template>
          <template #cell-share="{ row }">
            <span class="font-mono text-xs text-fg-3 tabular-nums">{{ (row as AssemblyStageRow).share }}</span>
          </template>
        </IxDataTable>
      </div>
      <GovernPendingData
        v-else
        title="Assembly"
        :contract="EXPLORE_TRACE_DETAIL_CONTRACT"
      />
    </div>

    <!-- Directive -->
    <div class="min-w-0">
      <p class="mb-1.5 text-xs font-medium text-fg-1">Directive</p>
      <div v-if="directive" class="min-w-0 rounded-lg border border-line-subtle bg-surface px-3.5 py-2.5">
        <dl class="flex flex-col gap-1.5 text-xs">
          <div class="flex items-baseline justify-between gap-3">
            <dt class="shrink-0 text-fg-3">Version id</dt>
            <dd class="min-w-0">
              <GovernCopyId
                v-if="directive.directive_version_id"
                :id="directive.directive_version_id"
                label="Directive version id"
                truncate
              />
              <span v-else class="text-right font-mono text-[0.6875rem] text-fg-3">Not recorded</span>
            </dd>
          </div>
          <div class="flex items-baseline justify-between gap-3">
            <dt class="shrink-0 text-fg-3">Content hash</dt>
            <dd class="min-w-0">
              <GovernCopyId v-if="directive.content_hash" :id="directive.content_hash" label="Content hash" truncate />
              <span v-else class="text-right font-mono text-[0.6875rem] text-fg-3">Not recorded</span>
            </dd>
          </div>
          <div class="flex items-baseline justify-between gap-3">
            <dt class="shrink-0 text-fg-3">Schema</dt>
            <dd class="min-w-0 truncate text-right font-mono text-xs text-fg-1">{{ directive.schema_version }}</dd>
          </div>
        </dl>
      </div>
      <GovernPendingData
        v-else
        title="Directive"
        :contract="EXPLORE_TRACE_DETAIL_CONTRACT"
      />
    </div>

    <!-- Candidates -->
    <div class="min-w-0">
      <p class="mb-1.5 flex flex-wrap items-baseline justify-between gap-2">
        <span class="text-xs font-medium text-fg-1">Retrieval candidates</span>
        <span class="font-mono text-[0.6875rem] leading-4 text-fg-3">
          {{ formatGovernNumber(candidates.length) }} returned
          <span v-if="notPackedCount"> · {{ formatGovernNumber(notPackedCount) }} not packed</span>
        </span>
      </p>

      <div
        v-if="candidates.length"
        class="min-w-0 overflow-hidden rounded-lg border border-line-subtle"
      >
        <IxDataTable
          :columns="candidateColumns"
          :rows="rankedCandidates"
          label="Retrieval candidates"
          :row-key="candidateKey"
        >
          <template #cell-memory="{ row }">
            <div class="min-w-0">
              <GovernCopyId :id="(row as CandidateRow).memory_id" label="Memory id" truncate />
            </div>
          </template>
          <template #cell-retrieved="{ row }">
            <span class="font-mono text-xs text-fg-2 tabular-nums">{{ formatNumber((row as CandidateRow).retrieval_rank) }}</span>
          </template>
          <template #cell-final="{ row }">
            <span
              class="font-mono text-xs tabular-nums"
              :class="(row as CandidateRow).final_rank === null ? 'text-fg-3' : 'text-fg-1'"
            >
              {{ candidateFinal(row as CandidateRow) }}
            </span>
          </template>
          <template #cell-movement="{ row }">
            <span class="font-mono text-xs tabular-nums" :class="candidateMovementClass(row as CandidateRow)">
              {{ candidateMovement(row as CandidateRow) }}
            </span>
          </template>
          <template #cell-category="{ row }">
            <span class="truncate font-mono text-xs text-fg-2" :title="(row as CandidateRow).category ?? ''">
              {{ (row as CandidateRow).category ?? "Not recorded" }}
            </span>
          </template>
          <template #cell-tokens="{ row }">
            <span class="font-mono text-xs text-fg-2 tabular-nums" :title="candidateTokensTitle(row as CandidateRow)">
              {{ candidateTokens(row as CandidateRow) }}
            </span>
          </template>
          <template #cell-exclusion="{ row }">
            <span
              class="truncate text-xs"
              :class="exclusionClass((row as CandidateRow).exclusion)"
              :title="candidateExclusionTitle(row as CandidateRow)"
            >
              {{ exclusionLabel((row as CandidateRow).exclusion) }}
            </span>
          </template>
          <template #cell-score="{ row }">
            <span class="font-mono text-xs text-fg-1 tabular-nums" :title="candidateScoreTitle(row as CandidateRow)">
              {{ candidateScore(row as CandidateRow) }}
            </span>
          </template>
        </IxDataTable>
      </div>
      <GovernPendingData
        v-else
        title="Retrieval candidates"
        :contract="EXPLORE_TRACE_DETAIL_CONTRACT"
      />

      <p v-if="detail.score_schema_note" class="mt-1.5 font-mono text-[0.6875rem] leading-4 text-fg-3">
        {{ detail.score_schema_note }}
      </p>
    </div>
  </section>
</template>
