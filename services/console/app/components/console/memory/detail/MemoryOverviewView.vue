<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxHisto from "@/components/ix/IxHisto.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import MemoryNotExposedChip from "@/components/console/memory/list/MemoryNotExposedChip.vue"
import MemoryContentBlock from "./MemoryContentBlock.vue"
import {
  useProposedMemory,
  memoryRetrievalRows,
  proposedMemoryForRecord,
  readableMemoryText,
  retrievalSeries,
  type MemoryRetrievalRow,
} from "@/lib/memory-content"
import { memoryEventRows, memoryProvenance, useMemoryDetail } from "@/lib/memory-detail"
import { memorySessionHref } from "@/lib/memory-list"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"

/**
 * `/memories/:id` — the Overview tab (board 21).
 *
 * The board's two panels: `Where this came from` (served provenance rows plus the
 * fields no contract carries) and, beside it, `Recent retrievals` (five columns)
 * over `Retrievals per day`. The remembered text, the event log and the retrieval
 * list are the proposed memory contract, so every panel that shows them carries a
 * "Proposed contract" chip.
 *
 * The proposed contract names one memory. When it is not the record on screen its
 * content and rows are withheld rather than joined to this record, and the panel
 * shows only its chip and the dashed not-exposed row.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const memory = computed(() => read.memory)
const proposedMemory = computed(() => proposedMemoryForRecord(proposed, memory.value?.id ?? null))
const covered = computed(() => proposedMemory.value.matched)
const proposedId = computed(() => proposedMemory.value.content?.memory_id ?? "")
const readable = computed(() =>
  proposedMemory.value.content
    ? readableMemoryText(proposedMemory.value.content)
    : { text: null, note: null, captured: false },
)

const provenance = computed(() => (memory.value ? memoryProvenance(memory.value) : null))

/**
 * Board 21's provenance card, in its order. A row the contract serves carries its
 * value; a row it does not carries the dashed not-exposed marker. `Source message`
 * is the content block above the list.
 */
type ProvenanceItem =
  | { kind: "row"; label: string; value: string; mono?: boolean; href?: string | null }
  | { kind: "missing"; label: string }

const provenanceItems = computed<ProvenanceItem[]>(() => {
  const value = provenance.value
  const record = memory.value
  if (!value || !record) return []
  return [
    {
      kind: "row",
      label: "Source session",
      value: value.sessionId ?? "Not attached",
      mono: true,
      href: memorySessionHref(value.sessionId),
    },
    { kind: "missing", label: "Turn" },
    { kind: "missing" as const, label: "Extractor" },
    { kind: "row" as const, label: "Extracted at", value: value.createdLabel, mono: true },
    { kind: "missing" as const, label: "Dedup check" },
    { kind: "row" as const, label: "Last updated", value: value.updatedLabel, mono: true },
    { kind: "row" as const, label: "Agent ID", value: record.agent_id, mono: true },
    { kind: "row" as const, label: "Content tokens", value: formatGovernNumber(record.content_tokens), mono: true },
  ]
})

const events = computed(() => (proposedId.value ? memoryEventRows(proposedMemory.value.events, proposedId.value) : []))
const recentRetrievals = computed(() =>
  proposedId.value ? memoryRetrievalRows(proposedMemory.value.retrievals, proposedId.value).slice(0, 3) : [],
)
const series = computed(() => retrievalSeries(proposedMemory.value.retrievals, proposedId.value, 30))

/**
 * Board 21's five columns, in the board's order. `Session that used it` and
 * `Agent` are the two the proposed retrieval contract does not carry: the row
 * holds a session id and no agent, so both cells say so rather than guessing a
 * title from the id. `Turn`, `Score` and `When` are served.
 */
const retrievalColumns: IxTableColumn<never>[] = [
  { key: "session", header: "Session that used it", value: (row) => (row as MemoryRetrievalRow).sessionShort },
  { key: "agent", header: "Agent", width: "6.5rem" },
  { key: "turn", header: "Turn", width: "4rem", align: "right", value: (row) => (row as MemoryRetrievalRow).turnLabel },
  { key: "score", header: "Score", width: "4.5rem", align: "right", value: (row) => (row as MemoryRetrievalRow).scoreLabel },
  { key: "when", header: "When", width: "4.5rem", mono: true, value: (row) => (row as MemoryRetrievalRow).whenLabel },
]
</script>

<template>
  <div v-if="memory" class="flex min-w-0 flex-col gap-4">
    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <div class="flex min-w-0 flex-col gap-4">
        <IxPanel title="Where this came from" sub="provenance">
          <div class="flex flex-col gap-3">
            <MemoryContentBlock
              :covered="covered"
              :captured="readable.captured"
              :text="readable.text"
              :redaction-note="readable.note"
            />
            <div class="flex flex-col">
              <template v-for="item in provenanceItems" :key="item.label">
                <dl
                  v-if="item.kind === 'row'"
                  class="flex h-8 items-center justify-between gap-3 border-b border-line-subtle last:border-b-0"
                >
                  <dt class="text-[0.84375rem] text-fg-3">{{ item.label }}</dt>
                  <dd class="min-w-0 truncate text-[0.84375rem] text-fg-1" :class="{ 'font-mono tabular-nums': item.mono }">
                    <NuxtLink
                      v-if="item.href"
                      :to="item.href"
                      class="underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                      {{ item.value }}
                    </NuxtLink>
                    <template v-else>{{ item.value }}</template>
                  </dd>
                </dl>
                <IxNotExposed
                  v-else
                  :label="item.label"
                  reason="not in this contract"
                  source="v2-contracts/memory"
                />
              </template>
            </div>
          </div>
        </IxPanel>

        <IxPanel title="Lifecycle events">
          <template #actions>
            <IxProposedChip subject="lifecycle events" />
          </template>
          <div v-if="events.length > 0" class="flex flex-col">
            <div
              v-for="event in events"
              :key="event.id"
              class="flex flex-wrap items-baseline gap-2 border-b border-line-subtle py-2 last:border-b-0"
            >
              <IxChip mono>{{ event.typeLabel }}</IxChip>
              <span class="font-mono text-[0.6875rem] text-fg-3">{{ event.atLabel }}</span>
              <span v-if="event.note" class="min-w-0 flex-1 text-xs text-fg-2">{{ event.note }}</span>
            </div>
          </div>
          <div v-else-if="covered" class="text-xs text-fg-3">No event recorded.</div>
          <IxNotExposed v-else label="Lifecycle events" reason="not in this contract" source="v2-contracts/memory" />
        </IxPanel>
      </div>

      <div class="flex min-w-0 flex-col gap-4">
        <IxPanel title="Recent retrievals" flush>
          <template #actions>
            <IxProposedChip subject="retrieval list" />
          </template>
          <IxDataTable
            v-if="recentRetrievals.length > 0"
            :columns="retrievalColumns"
            :rows="recentRetrievals"
            label="Recent retrievals of this memory"
            :row-key="(row) => (row as MemoryRetrievalRow).id"
            title-key="session"
            density="tall"
          >
            <template #cell-session="{ row }">
              <span class="flex min-w-0 flex-col gap-1">
                <span class="truncate font-mono text-xs text-fg-1">{{ (row as MemoryRetrievalRow).sessionShort }}</span>
                <MemoryNotExposedChip
                  label="title"
                  reason="not in the proposed retrieval contract"
                  source="v2-contracts/memory"
                />
              </span>
            </template>
            <template #cell-agent>
              <MemoryNotExposedChip label="agent" reason="not in the proposed retrieval contract" source="v2-contracts/memory" />
            </template>
            <template #cell-turn="{ row }">
              <span class="font-mono text-xs tabular-nums">{{ (row as MemoryRetrievalRow).turnLabel }}</span>
            </template>
            <template #cell-score="{ row }">
              <span class="font-mono text-xs tabular-nums">{{ (row as MemoryRetrievalRow).scoreLabel }}</span>
            </template>
            <template #cell-when="{ row }">
              <span class="font-mono text-xs whitespace-nowrap text-fg-3">
                {{ formatGovernClock((row as MemoryRetrievalRow).at) }}
              </span>
            </template>
          </IxDataTable>
          <p v-else-if="covered" class="px-4 py-3 text-xs text-fg-3">No retrieval recorded.</p>
          <div v-else class="px-4 py-3">
            <IxNotExposed label="Recent retrievals" reason="not in this contract" source="v2-contracts/memory" />
          </div>
        </IxPanel>

        <IxPanel title="Retrievals per day">
          <template #actions>
            <IxProposedChip subject="retrieval series" />
          </template>
          <div class="flex flex-col gap-2">
            <template v-if="series.buckets.length > 0">
              <IxHisto
                :bars="series.bars"
                :height="48"
                tone="memory"
                :label="`Retrievals per day for this memory: ${series.total} in the last ${series.days} days across ${series.sessions} sessions`"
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
      </div>
    </div>
  </div>
</template>
