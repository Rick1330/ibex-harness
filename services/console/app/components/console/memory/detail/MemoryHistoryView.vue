<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import { useProposedMemory } from "@/lib/memory-content"
import { memoryEventRows } from "@/lib/memory-detail"

/**
 * `/memories/:id/history` — the History tab (board 21's `Lifecycle events` panel).
 *
 * The board's one panel: a type chip, the note, and the time for each event. The
 * event log is the proposed memory contract and carries its chip.
 */
const proposed = useProposedMemory()

const proposedId = computed(() => proposed.content.memory_id)
const events = computed(() => memoryEventRows(proposed.events, proposedId.value))
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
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
          <span v-if="event.note" class="min-w-0 flex-1 text-xs text-fg-2">{{ event.note }}</span>
          <span class="font-mono text-[0.6875rem] text-fg-3">{{ event.atLabel }}</span>
        </div>
      </div>
      <div v-else class="text-xs text-fg-3">No event recorded.</div>
    </IxPanel>
  </div>
</template>
