<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import MemoryNotExposedChip from "@/components/console/memory/list/MemoryNotExposedChip.vue"
import MemoryProposedNote from "./MemoryProposedNote.vue"
import { useProposedMemory } from "@/lib/memory-content"
import {
  LINEAGE_RELATIONSHIP_LABELS,
  lineageTargetLinkable,
  memoryHref,
  memoryLineageNodes,
  memoryLineageSummary,
  proposedLineage,
  useMemoryDetail,
} from "@/lib/memory-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import type { OperatorMemoryLineageEdge, OperatorMemoryLineageTarget } from "~~/shared/operator/contracts"

/**
 * `/memories/:id/lineage` — the Lineage tab (board 23).
 *
 * The five-node chain (source → extraction → merge → memory → use) is built from
 * served fields wherever they exist: the source session, the classification and
 * confidence, the merge target, the record itself and its retrieval count. The
 * merged-from and supersedes panels use the live typed lineage edges; the proposed
 * contract contributes only the supersedes/merged_into ids it declares, and those
 * are marked proposed.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const memory = computed(() => read.memory)
const proposedId = computed(() => proposed.content.memory_id)
const proposedLineageForMemory = computed(() => proposedLineage(proposed.lineage, proposedId.value))

const nodes = computed(() => {
  const value = memory.value
  if (!value) return []
  const proposedSession = proposed.events[0]?.origin_session_id ?? null
  return memoryLineageNodes(value, proposedSession)
})

const summary = computed(() => (memory.value ? memoryLineageSummary(memory.value.lineage) : null))

function targetHref(target: OperatorMemoryLineageTarget): string {
  return memoryHref(target.id, read.returnTo)
}

function targetState(target: OperatorMemoryLineageTarget): string {
  return target.tombstoned ? `${target.status} · tombstoned` : target.status
}

function edgeState(edge: OperatorMemoryLineageEdge): string {
  return edge.tombstoned ? `${edge.status} · tombstoned` : edge.status
}

function edgeLabel(edge: OperatorMemoryLineageEdge): string {
  return LINEAGE_RELATIONSHIP_LABELS[edge.relationship_type]
}
</script>

<template>
  <div v-if="memory && summary" class="flex min-w-0 flex-col gap-4">
    <MemoryProposedNote :memory-id="read.memoryId" :proposed-memory-id="proposedId" />

    <IxPanel title="Where it came from and where it went" sub="source → extraction → merge → memory → use">
      <template #actions>
        <IxProposedChip subject="lineage chain" />
      </template>

      <!-- Scrollable on a phone: the chain is wider than 390. `tabindex="0"` makes
           the overflow reachable from the keyboard (`scrollable-region-focusable`),
           and the region name says what is being scrolled. -->
      <div
        class="ix-scroll flex min-w-0 items-stretch gap-2 overflow-x-auto pb-1"
        tabindex="0"
        role="region"
        aria-label="Lineage chain, scrollable"
      >
        <template v-for="(node, index) in nodes" :key="node.id">
          <div
            class="flex min-w-[9rem] flex-1 flex-col gap-1 rounded-lg border px-3 py-2"
            :class="{
              'border-memory/40 bg-memory-tint': node.tone === 'memory',
              'border-warn/40 bg-warn-tint': node.tone === 'warn',
              'border-line bg-raised': node.tone === 'neutral',
            }"
          >
            <span class="flex items-center gap-1.5">
              <span class="text-[0.6875rem] font-medium tracking-wide text-fg-3 uppercase">{{ node.label }}</span>
              <IxProposedChip v-if="node.proposed" subject="source" />
            </span>
            <span class="text-xs leading-5 text-fg-1">{{ node.detail }}</span>
          </div>
          <span v-if="index < nodes.length - 1" class="self-center font-mono text-xs text-fg-3" aria-hidden="true">→</span>
        </template>
      </div>

      <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
        The chain is drawn from served ids and counters. Source turn, extractor and the dedup threshold are proposed
        contract fields and are not guessed here.
      </p>
    </IxPanel>

    <div class="grid min-w-0 gap-4 lg:grid-cols-2">
      <IxPanel title="Merged from">
        <template #actions>
          <IxProposedChip subject="merge" />
        </template>

        <div v-if="proposedLineageForMemory?.mergedInto" class="flex flex-wrap items-center gap-2 text-xs">
          <span class="font-mono text-fg-1">{{ proposedLineageForMemory.mergedInto.slice(0, 8) }}…</span>
          <IxChip mono>merged in</IxChip>
          <span class="text-fg-3">proposed contract</span>
        </div>
        <div v-else-if="summary.mergedInto" class="flex flex-wrap items-center gap-2 text-xs">
          <NuxtLink
            v-if="lineageTargetLinkable(summary.mergedInto)"
            :to="targetHref(summary.mergedInto)"
            class="font-mono text-fg-1 underline-offset-2 hover:underline"
          >
            {{ summary.mergedInto.label }}
          </NuxtLink>
          <span v-else class="font-mono text-fg-3">{{ summary.mergedInto.label }}</span>
          <span class="text-fg-3">· {{ targetState(summary.mergedInto) }}</span>
        </div>
        <p v-else class="text-xs text-fg-3">No merge target is recorded for this memory.</p>
      </IxPanel>

      <IxPanel title="Supersedes / superseded by">
        <dl class="flex flex-col gap-3">
          <div>
            <dt class="ix-label">Supersedes</dt>
            <dd class="mt-0.5 text-xs text-fg-2">
              <template v-if="proposedLineageForMemory?.supersedes">
                <span class="font-mono">{{ proposedLineageForMemory.supersedes.slice(0, 8) }}…</span>
                <span class="text-fg-3"> · proposed</span>
              </template>
              <template v-else-if="summary.replaces.length > 0">
                <span class="font-mono">{{ summary.replaces[0]!.memory_id.slice(0, 8) }}…</span>
                <span class="text-fg-3"> · {{ edgeLabel(summary.replaces[0]!) }}</span>
              </template>
              <span v-else class="text-fg-3">none</span>
            </dd>
          </div>
          <div>
            <dt class="ix-label">Superseded by</dt>
            <dd class="mt-0.5 text-xs text-fg-2">
              <NuxtLink
                v-if="summary.supersededBy && lineageTargetLinkable(summary.supersededBy)"
                :to="targetHref(summary.supersededBy)"
                class="font-mono text-fg-1 underline-offset-2 hover:underline"
              >
                {{ summary.supersededBy.label }}
              </NuxtLink>
              <span v-else-if="summary.supersededBy" class="font-mono text-fg-3">
                {{ summary.supersededBy.label }} · {{ targetState(summary.supersededBy) }}
              </span>
              <span v-else class="text-fg-3">none · no newer version</span>
            </dd>
          </div>
          <div>
            <dt class="ix-label">Resolved head</dt>
            <dd class="mt-0.5 text-xs text-fg-2">
              <template v-if="summary.tip && summary.tip.id !== memory.id">
                <NuxtLink
                  v-if="lineageTargetLinkable(summary.tip)"
                  :to="targetHref(summary.tip)"
                  class="font-mono text-fg-1 underline-offset-2 hover:underline"
                >
                  {{ summary.tip.label }}
                </NuxtLink>
                <span v-else class="font-mono text-fg-3">{{ summary.tip.label }} · {{ targetState(summary.tip) }}</span>
              </template>
              <span v-else class="text-fg-2">This memory</span>
            </dd>
          </div>
        </dl>

        <p class="mt-3 text-[0.6875rem] leading-4 text-fg-3">
          The resolved head stops after five links, so a longer chain reports its last reachable step rather than the
          true end. Relationship notes are not part of this contract.
        </p>
      </IxPanel>
    </div>

    <IxPanel title="Related memories" :sub="summary.edgesTruncated ? 'edge lists truncated to 20' : undefined">
      <div v-if="summary.replaces.length === 0 && summary.replacedBy.length === 0" class="flex flex-col gap-2">
        <p class="text-xs text-fg-3">No typed lineage edge connects this memory to another record.</p>
        <MemoryNotExposedChip label="related memories" reason="no edges recorded" source="operator.memories.read.v1" />
      </div>

      <div v-else class="grid min-w-0 gap-3 sm:grid-cols-2">
        <div v-if="summary.replaces.length > 0">
          <p class="ix-label">Outgoing</p>
          <ul class="mt-1 flex flex-col gap-1 text-xs">
            <li v-for="edge in summary.replaces" :key="`out-${edge.memory_id}-${edge.relationship_type}`">
              <NuxtLink
                v-if="lineageTargetLinkable(edge)"
                :to="memoryHref(edge.memory_id, read.returnTo)"
                class="font-mono text-fg-1 hover:underline"
              >
                {{ edge.memory_id.slice(0, 8) }}…
              </NuxtLink>
              <span v-else class="font-mono text-fg-3">{{ edge.memory_id.slice(0, 8) }}…</span>
              <span class="text-fg-3">
                · {{ edgeLabel(edge) }} · confidence {{ edge.confidence.toFixed(2) }} · {{ edgeState(edge) }}
              </span>
            </li>
          </ul>
        </div>

        <div v-if="summary.replacedBy.length > 0">
          <p class="ix-label">Incoming</p>
          <ul class="mt-1 flex flex-col gap-1 text-xs">
            <li v-for="edge in summary.replacedBy" :key="`in-${edge.memory_id}-${edge.relationship_type}`">
              <NuxtLink
                v-if="lineageTargetLinkable(edge)"
                :to="memoryHref(edge.memory_id, read.returnTo)"
                class="font-mono text-fg-1 hover:underline"
              >
                {{ edge.memory_id.slice(0, 8) }}…
              </NuxtLink>
              <span v-else class="font-mono text-fg-3">{{ edge.memory_id.slice(0, 8) }}…</span>
              <span class="text-fg-3">
                · {{ edgeLabel(edge) }} · confidence {{ edge.confidence.toFixed(2) }} · {{ edgeState(edge) }}
              </span>
            </li>
          </ul>
        </div>
      </div>
    </IxPanel>

    <p class="text-[0.6875rem] leading-4 text-fg-3">
      Lineage is metadata: relationship type, confidence, and the other record's state. It carries
      {{ formatGovernNumber(memory.lineage.replaces.length + memory.lineage.replaced_by.length) }} edges on this read.
    </p>
  </div>
</template>
