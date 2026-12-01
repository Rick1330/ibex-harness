<script setup lang="ts">
import { computed, ref } from "vue"
import { X } from "@lucide/vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import IxHisto from "@/components/ix/IxHisto.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import MemoryNotExposedChip from "@/components/console/memory/list/MemoryNotExposedChip.vue"
import { memoryRetrievalRows, proposedMemoryForRecord, retrievalSeries, useProposedMemory } from "@/lib/memory-content"
import {
  DEFAULT_RETRIEVAL_FILTERS,
  buildRetrievalFacets,
  filterRetrievalRows,
  type RetrievalFilters,
  type RetrievalScoreBucket,
  useMemoryDetail,
} from "@/lib/memory-detail"
import { formatGovernNumber } from "@/lib/govern-format"

/**
 * `/memories/:id/retrievals` — the Retrievals tab (board 22).
 *
 * The proposed retrieval contract carries the session id, turn, score, whether
 * the memory was packed into the prompt, the rank and the time. It does not carry
 * the session title or the agent, so those two columns render the dashed
 * not-exposed marker rather than a guessed label. Facets and the free-text field
 * filter the loaded list; the page states that, because the read has no
 * server-side filter for them.
 *
 * The proposed contract names one memory. When it is not the record on screen its
 * retrievals are withheld rather than listed as this memory's, and the tab shows
 * the dashed not-exposed row beneath the panel's chip.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const proposedMemory = computed(() => proposedMemoryForRecord(proposed, read.memory?.id ?? null))
const covered = computed(() => proposedMemory.value.matched)
const proposedId = computed(() => proposedMemory.value.content?.memory_id ?? "")
const rows = computed(() => (proposedId.value ? memoryRetrievalRows(proposedMemory.value.retrievals, proposedId.value) : []))
const series = computed(() => retrievalSeries(proposedMemory.value.retrievals, proposedId.value, 30))

const filters = ref<RetrievalFilters>({ ...DEFAULT_RETRIEVAL_FILTERS })

const facets = computed(() => {
  const built = buildRetrievalFacets(rows.value, filters.value)
  return [
    { field: "packed", label: "Packed", values: built.packed },
    { field: "turn", label: "Turn", values: built.turn },
    { field: "score", label: "Score", values: built.score },
  ].filter((facet) => facet.values.length > 0)
})

const filtered = computed(() => filterRetrievalRows(rows.value, filters.value))
const resultText = computed(
  () => `${formatGovernNumber(filtered.value.length)} in ${formatGovernNumber(series.value.days)} d`,
)

function onFacetToggle(field: string, value: string, selected: boolean): void {
  if (field === "packed") {
    filters.value.packed = selected ? (value as "yes" | "no") : null
    return
  }
  if (field === "turn") {
    filters.value.turn = selected ? Number(value) : null
    return
  }
  if (field === "score") {
    filters.value.score = selected ? (value as RetrievalScoreBucket) : null
  }
}

function onSearch(event: Event): void {
  filters.value.search = (event.target as HTMLInputElement).value
}

function clearFilters(): void {
  filters.value = { ...DEFAULT_RETRIEVAL_FILTERS }
}
</script>

<template>
  <div v-if="read.memory" class="flex min-w-0 flex-col gap-4">
    <IxPanel title="Retrievals per day" :sub="`${series.days} d`" flush>
      <template #actions>
        <IxProposedChip subject="retrieval series" />
      </template>

      <div class="flex flex-col gap-3 px-4 py-3">
        <template v-if="series.buckets.length > 0">
          <IxHisto
            :bars="series.bars"
            :height="56"
            tone="memory"
            :label="`Retrievals per day: ${series.total} in the last ${series.days} days across ${series.sessions} sessions`"
          />
          <p class="text-xs text-fg-3">
            {{ formatGovernNumber(series.total) }} in {{ series.days }} d ·
            {{ formatGovernNumber(series.sessions) }} {{ series.sessions === 1 ? "session" : "sessions" }}
          </p>
        </template>
        <p v-else-if="covered" class="text-xs text-fg-3">No retrieval recorded.</p>
        <IxNotExposed v-else label="Retrievals per day" reason="not in this contract" source="v2-contracts/memory" />
      </div>
    </IxPanel>

    <div v-if="covered" class="flex flex-wrap items-center gap-2">
      <label class="flex min-w-0 flex-1 items-center gap-2">
        <span class="sr-only">Filter retrievals</span>
        <input
          type="search"
          class="ix-input h-8 min-w-0 flex-1 text-xs"
          placeholder="Filter retrievals by session, turn, score…"
          :value="filters.search"
          @input="onSearch"
        >
      </label>
      <button
        v-if="filters.search || filters.packed || filters.turn !== null || filters.score"
        type="button"
        class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
        @click="clearFilters"
      >
        <X :size="12" :stroke-width="2" aria-hidden="true" />
        Clear
      </button>
    </div>

    <div v-if="covered" class="grid min-w-0 gap-4 lg:grid-cols-[230px_minmax(0,1fr)]">
      <aside class="min-w-0" aria-label="Retrieval filters">
        <IxFacetPanel
          :facets="facets"
          :local-count="rows.length"
          @toggle="onFacetToggle"
          @clear="clearFilters"
        >
          <div class="flex flex-col gap-2 border-t border-line-subtle pt-3">
            <h3 class="text-xs font-medium text-fg-3">Agent</h3>
            <MemoryNotExposedChip label="agent" reason="not in the proposed retrieval contract" source="v2-contracts/memory" />
          </div>
        </IxFacetPanel>
      </aside>

      <IxPanel title="Retrievals" :sub="resultText" flush class="min-w-0">
        <template #actions>
          <IxProposedChip subject="retrieval list" />
        </template>

        <!-- A scroll container is a tab stop of its own: without one, a keyboard
             reader at 390 cannot reach the columns that overflow, and axe reports
             `scrollable-region-focusable`. The table keeps its own semantics, so
             the wrapper is a named region rather than a second table role. -->
        <div class="ix-scroll min-w-0 overflow-auto" tabindex="0" role="region" aria-label="Retrievals table, scrollable">
          <table class="retrieval-table w-full min-w-[52rem] table-fixed border-separate border-spacing-0">
            <caption class="sr-only">
              Retrievals of this memory from the proposed retrieval contract. Session title and agent are not in that
              contract and are marked not exposed.
            </caption>
            <colgroup>
              <col>
              <col class="w-[9rem]">
              <col class="w-[4.5rem]">
              <col class="w-[5rem]">
              <col class="w-[7rem]">
              <col class="w-[4.5rem]">
              <col class="w-[5.5rem]">
            </colgroup>
            <thead>
              <tr>
                <th scope="col">Session that used it</th>
                <th scope="col">Agent</th>
                <th scope="col" data-align="right">Turn</th>
                <th scope="col" data-align="right">Score</th>
                <th scope="col">Packed</th>
                <th scope="col" data-align="right">Rank</th>
                <th scope="col">When</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in filtered" :key="row.id">
                <td class="!whitespace-normal">
                  <span class="flex min-w-0 flex-col gap-0.5">
                    <span class="font-mono text-xs text-fg-1">{{ row.sessionShort }}</span>
                    <MemoryNotExposedChip label="title" reason="not in the proposed retrieval contract" source="v2-contracts/memory" />
                  </span>
                </td>
                <td>
                  <MemoryNotExposedChip label="agent" reason="not in the proposed retrieval contract" source="v2-contracts/memory" />
                </td>
                <td data-align="right" class="font-mono text-xs tabular-nums">{{ row.turnLabel }}</td>
                <td data-align="right" class="font-mono text-xs tabular-nums">{{ row.scoreLabel }}</td>
                <td class="text-xs text-fg-2">{{ row.packedLabel }}</td>
                <td data-align="right" class="font-mono text-xs tabular-nums">{{ row.rankLabel }}</td>
                <td class="font-mono text-xs whitespace-nowrap">{{ row.whenLabel }}</td>
              </tr>
            </tbody>
          </table>
          <div v-if="filtered.length === 0" class="px-4 py-8 text-center">
            <p class="text-sm font-medium text-fg-1">No retrievals match these filters</p>
          </div>
        </div>
      </IxPanel>
    </div>

    <IxNotExposed v-if="!covered" label="Retrievals" reason="not in this contract" source="v2-contracts/memory" />
  </div>
</template>

<style scoped>
.retrieval-table {
  font-size: 0.84375rem;
}
.retrieval-table thead th {
  position: sticky;
  top: 0;
  z-index: 10;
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
.retrieval-table thead th[data-align="right"],
.retrieval-table tbody td[data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.retrieval-table tbody td {
  height: 2.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.5rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
}
.retrieval-table tbody tr:last-child td {
  border-bottom: 0;
}
</style>
