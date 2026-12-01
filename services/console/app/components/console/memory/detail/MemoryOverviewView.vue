<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxHisto from "@/components/ix/IxHisto.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import GovernStatTile from "@/components/console/govern/primitives/GovernStatTile.vue"
import MemoryNotExposedChip from "@/components/console/memory/list/MemoryNotExposedChip.vue"
import MemoryContentBlock from "./MemoryContentBlock.vue"
import MemoryProposedNote from "./MemoryProposedNote.vue"
import { useProposedMemory, memoryRetrievalRows, retrievalSeries, readableMemoryText, type MemoryRetrievalRow } from "@/lib/memory-content"
import {
  MEMORY_PROVENANCE_MISSING,
  memoryCounters,
  memoryEventRows,
  memoryIdentity,
  memoryProvenance,
  useMemoryDetail,
} from "@/lib/memory-detail"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"

/**
 * `/memories/:id` — the Overview tab (board 21).
 *
 * Live fields fill identity, classification, provenance ids, counters and the
 * lineage summary. The remembered text, the event log and the retrieval list are
 * the proposed memory contract, so every panel that shows them carries a
 * "Proposed contract" chip. When the proposed fixture describes a different
 * memory, the tab says so before the panels rather than letting a reader assume
 * the text is this record's capture.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const memory = computed(() => read.memory)
const proposedId = computed(() => proposed.content.memory_id)
const readable = computed(() => readableMemoryText(proposed.content))

const identity = computed(() =>
  (memory.value ? memoryIdentity(memory.value) : []).map((item) => ({
    label: item.label,
    value: item.value,
    mono: item.mono,
  })),
)

const counters = computed(() => (memory.value ? memoryCounters(memory.value) : []))

const provenance = computed(() => (memory.value ? memoryProvenance(memory.value) : null))

const provenanceRows = computed(() => {
  const value = provenance.value
  if (!value) return []
  return [
    { label: "Source", value: value.sourceLabel },
    { label: "Source session", value: value.sessionId ?? "Not attached", mono: true },
    { label: "Extracted at", value: value.createdLabel, mono: true },
    { label: "Last updated", value: value.updatedLabel, mono: true },
    { label: "Valid from", value: value.validFromLabel, mono: true },
    { label: "Valid until", value: value.validUntilLabel, mono: true },
    { label: "Expires", value: value.expiresLabel, mono: true },
  ]
})

const provenanceMissing = computed(() => MEMORY_PROVENANCE_MISSING.filter((item) => item.label !== "Source message"))

const events = computed(() => memoryEventRows(proposed.events, proposedId.value))
const recentRetrievals = computed(() => memoryRetrievalRows(proposed.retrievals, proposedId.value).slice(0, 3))
const series = computed(() => retrievalSeries(proposed.retrievals, proposedId.value, 30))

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
    <IxPanel title="Memory record" sub="operator.memories.read.v1">
      <IxKv :items="identity" label="Memory identity" />
    </IxPanel>

    <section class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-label="Memory counters">
      <GovernStatTile
        v-for="counter in counters"
        :key="counter.label"
        :label="counter.label"
        :value="counter.value"
        :helper="counter.helper"
        :tone="counter.tone ?? 'default'"
        compact
      />
    </section>

    <MemoryProposedNote :memory-id="read.memoryId" :proposed-memory-id="proposedId" />

    <!-- Board 21 gives the retrieval panel the widest column of the row (1.3
         against the two 1.2s), because its five-column table needs the width.
         The proportional split keeps that shape: at 420px the board's own
         headers alone overflowed the column into a scroll region. -->
    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <div class="flex min-w-0 flex-col gap-4">
        <IxPanel title="Where this came from" sub="provenance">
          <div class="flex flex-col gap-3">
            <MemoryContentBlock
              :covered="Boolean(proposedId)"
              :captured="readable.captured"
              :text="readable.text"
              :redaction-note="readable.note"
            />
            <IxKv :items="provenanceRows" label="Provenance" />
            <div class="flex flex-col gap-1.5">
              <IxNotExposed
                v-for="item in provenanceMissing"
                :key="item.label"
                :label="item.label"
                reason="not in this contract"
                :source="item.source"
              />
            </div>
            <p class="text-[0.6875rem] leading-4 text-fg-3">
              Source turn, extractor and the dedup check are proposed-contract fields. The live read carries the ids,
              the timestamps and the counters only.
            </p>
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
              <span v-else class="min-w-0 flex-1 text-xs text-fg-3">No note recorded.</span>
            </div>
          </div>
          <div v-else class="text-xs text-fg-3">The proposed contract lists no event for this memory.</div>
          <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
            The live record carries revision {{ formatGovernNumber(memory.lifecycle_revision) }} and
            {{ memory.tombstoned ? "is tombstoned" : "is not tombstoned" }}; its event log has no served route.
          </p>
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
          <p v-else class="px-4 py-3 text-xs text-fg-3">The proposed contract lists no retrieval for this memory.</p>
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
            <p v-else class="text-xs text-fg-3">The proposed contract lists no retrieval for this memory.</p>
          </div>
        </IxPanel>
      </div>
    </div>
  </div>
</template>
