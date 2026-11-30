<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import MemoryProposedNote from "./MemoryProposedNote.vue"
import { useProposedMemory } from "@/lib/memory-content"
import { memoryEventRows, useMemoryDetail } from "@/lib/memory-detail"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"

/**
 * `/memories/:id/history` — the History tab (board 21's `History 8`).
 *
 * The live record carries lifecycle revision and validity timestamps; the event
 * log (extracted → inserted → updated → merged → quarantined → deleted) is the
 * proposed memory contract. The tab shows the served revision facts always, and
 * the event stream under the proposed chip — with a mismatch note when the
 * fixture describes a different memory.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const memory = computed(() => read.memory)
const proposedId = computed(() => proposed.content.memory_id)
const events = computed(() => memoryEventRows(proposed.events, proposedId.value))

const revisionRows = computed(() => {
  const value = memory.value
  if (!value) return []
  return [
    { label: "Lifecycle revision", value: String(value.lifecycle_revision), mono: true },
    { label: "Status", value: value.status },
    { label: "Tombstoned", value: value.tombstoned ? "Yes" : "No" },
    { label: "Created", value: formatGovernStamp(value.created_at), mono: true },
    { label: "Updated", value: formatGovernStamp(value.updated_at), mono: true },
    { label: "Valid from", value: formatGovernStamp(value.valid_from), mono: true },
    { label: "Valid until", value: value.valid_until ? formatGovernStamp(value.valid_until) : "No end recorded", mono: true },
    { label: "Expires", value: value.expires_at ? formatGovernStamp(value.expires_at) : "No expiry recorded", mono: true },
  ]
})
</script>

<template>
  <div v-if="memory" class="flex min-w-0 flex-col gap-4">
    <MemoryProposedNote :memory-id="read.memoryId" :proposed-memory-id="proposedId" />

    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
    <IxPanel title="Lifecycle events" :sub="`${events.length} events`">
      <template #actions>
        <IxProposedChip subject="lifecycle events" />
      </template>

      <div v-if="events.length > 0" class="flex flex-col">
        <div
          v-for="event in events"
          :key="event.id"
          class="flex flex-wrap items-baseline gap-2 border-b border-line-subtle py-2.5 last:border-b-0"
        >
          <IxChip mono>{{ event.typeLabel }}</IxChip>
          <span class="font-mono text-[0.6875rem] text-fg-3">{{ event.atLabel }}</span>
          <span v-if="event.note" class="min-w-0 flex-1 text-xs text-fg-2">{{ event.note }}</span>
          <span v-else class="min-w-0 flex-1 text-xs text-fg-3">No note recorded.</span>
          <span class="w-full font-mono text-[0.6875rem] text-fg-3">
            origin
            {{ event.originSessionId ? `session ${event.originSessionId.slice(0, 8)}` : "session not recorded" }}
            · {{ event.originRunId ? `run ${event.originRunId}` : "run not recorded" }}
          </span>
        </div>
      </div>
      <div v-else class="text-xs text-fg-3">The proposed contract lists no event for this memory.</div>

      <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
        The event stream is a proposed contract with no served route. The record revision below is the live fact.
      </p>
    </IxPanel>

    <IxPanel title="Record revision" sub="operator.memories.read.v1">
      <IxKv :items="revisionRows" label="Record revision" />
      <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
        Revision {{ formatGovernNumber(memory.lifecycle_revision) }}. A higher revision means the record moved through
        that many lifecycle transitions; the transitions themselves are proposed.
      </p>
    </IxPanel>
    </div>
  </div>
</template>
