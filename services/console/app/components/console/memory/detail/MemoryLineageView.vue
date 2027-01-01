<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import MemoryNotExposedChip from "@/components/console/memory/list/MemoryNotExposedChip.vue"
import { useProposedMemory, proposedMemoryForRecord } from "@/lib/memory-content"
import {
  LINEAGE_RELATIONSHIP_LABELS,
  lineageTargetLinkable,
  memoryHref,
  memoryLifecycleSteps,
  memoryLineageOrigin,
  memoryLineageSummary,
  memoryLineageUse,
  proposedLineage,
  useMemoryDetail,
} from "@/lib/memory-detail"
import {
  MEMORY_CATEGORY_LABELS,
  MEMORY_STATUS_LABELS,
} from "@/lib/memory-list"
import { shortId } from "@/lib/session-list"
import type { OperatorMemoryLineageEdge, OperatorMemoryLineageTarget } from "~~/shared/operator/contracts"

/**
 * `/memories/:id/lineage` — the Lineage tab (board 23).
 *
 * The demo's two pieces: a three-column `Memory lineage` map (origin → record
 * → uses) over a dotted canvas and a vertical `Lifecycle events` chain. Both are
 * built from fields the detail read serves: the source session, the
 * classification and confidence, the supersession targets, the record itself
 * and its retrieval count. The merged-from and supersedes panels below carry
 * the live typed lineage edges; the proposed contract contributes only the
 * supersedes/merged_into ids it declares, and those are marked proposed. When
 * the proposed contract names another memory, its ids are withheld and the
 * panels fall back to the served lineage.
 */
const read = useMemoryDetail()
const proposed = useProposedMemory()

const memory = computed(() => read.memory)
const proposedMemory = computed(() => proposedMemoryForRecord(proposed, memory.value?.id ?? null))
const proposedLineageForMemory = computed(() => {
  const lineage = proposedMemory.value.lineage
  const memoryId = proposedMemory.value.content?.memory_id
  return lineage && memoryId ? proposedLineage(lineage, memoryId) : null
})

/** The first proposed event's session is the only proposed origin the fixture carries. */
const proposedSessionId = computed(() => proposedMemory.value.events[0]?.origin_session_id ?? null)

const origin = computed(() => (memory.value ? memoryLineageOrigin(memory.value, proposedSessionId.value) : null))
const use = computed(() => (memory.value ? memoryLineageUse(memory.value, read.returnTo) : null))
const steps = computed(() => (memory.value ? memoryLifecycleSteps(memory.value, proposedSessionId.value) : null))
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
  <div v-if="memory && summary && origin && use && steps" class="flex min-w-0 flex-col gap-4">
    <IxPanel title="Memory lineage" sub="Origin, changes and use">
      <template #actions>
        <IxProposedChip subject="lineage map" />
      </template>

      <!-- Three-column map (origin → record → uses) over a dotted canvas, as in
           the demo. It collapses to one column below 1100px, so it never needs a
           horizontal scroll region. -->
      <section class="lineage-map" aria-label="Memory lineage map">
        <div class="origin">
          <div v-if="origin.sessionHref" class="lineage-card">
            <small>Source session</small>
            <NuxtLink :to="origin.sessionHref" class="lineage-link" :title="origin.sessionId ?? undefined">
              {{ origin.sessionLabel }}
            </NuxtLink>
          </div>
          <div v-else class="lineage-card">
            <small>Source session</small>
            <span>{{ origin.sessionLabel }}</span>
            <span v-if="origin.proposedSessionLabel" class="mt-1 flex flex-wrap items-center gap-1.5">
              <IxProposedChip subject="source" />
              <span class="font-mono">{{ origin.proposedSessionLabel }}</span>
            </span>
          </div>

          <div
            v-for="relation in origin.relations"
            :key="`${relation.role}-${relation.id}`"
            class="lineage-card"
          >
            <small>{{ relation.role }}</small>
            <NuxtLink
              v-if="relation.linkable"
              :to="memoryHref(relation.id, read.returnTo)"
              class="lineage-link font-mono"
            >
              {{ relation.label }}
            </NuxtLink>
            <span v-else class="font-mono">{{ relation.label }}</span>
            <small class="lineage-state">{{ relation.state }}</small>
          </div>
        </div>

        <div class="record">
          <small>{{ MEMORY_STATUS_LABELS[memory.status] }} · confidence {{ memory.confidence.toFixed(2) }}</small>
          <span class="record-id font-mono" :title="memory.id">{{ shortId(memory.id) }}</span>
          <small class="lineage-state">
            {{ MEMORY_CATEGORY_LABELS[memory.category] }}<template v-if="memory.tombstoned"> · tombstoned</template>
          </small>
        </div>

        <div class="uses">
          <div class="lineage-card">
            <small>Retrievals</small>
            <NuxtLink v-if="use.retrievalsHref" :to="use.retrievalsHref" class="lineage-link">
              {{ use.label }}
            </NuxtLink>
            <span v-else>{{ use.label }}</span>
            <small v-if="use.lastRetrievedLabel" class="lineage-state">{{ use.lastRetrievedLabel }}</small>
          </div>
        </div>
      </section>
    </IxPanel>

    <IxPanel title="Lifecycle events" sub="Source, change and current record">
      <ol class="chain">
        <li>
          <small>{{ steps.extraction.createdAtLabel }}</small>
          <h3 class="chain-title">{{ steps.extraction.title }}</h3>
          <NuxtLink
            v-if="steps.extraction.sessionHref"
            :to="steps.extraction.sessionHref"
            class="chain-link font-mono"
            :title="origin.sessionId ?? undefined"
          >
            {{ steps.extraction.sessionLabel }}
          </NuxtLink>
          <span v-else>{{ steps.extraction.sessionLabel }}</span>
          <span v-if="steps.extraction.proposedSessionLabel" class="mt-1 flex flex-wrap items-center gap-1.5">
            <IxProposedChip subject="source" />
            <span class="font-mono">{{ steps.extraction.proposedSessionLabel }}</span>
          </span>
          <span class="mt-2 flex flex-wrap">
            <MemoryNotExposedChip
              label="source turn and extractor"
              reason="not in this contract"
              source="v2-contracts/memory"
            />
          </span>
        </li>
        <li v-for="relation in steps.relations" :key="`step-${relation.role}-${relation.id}`">
          <small>{{ relation.role }}</small>
          <NuxtLink
            v-if="relation.linkable"
            :to="memoryHref(relation.id, read.returnTo)"
            class="chain-title chain-link font-mono"
          >
            {{ relation.label }} →
          </NuxtLink>
          <span v-else class="chain-title font-mono">{{ relation.label }}</span>
          <span class="block text-xs text-fg-3">{{ relation.state }}</span>
        </li>
        <li v-if="proposedLineageForMemory?.supersedes">
          <small><IxProposedChip subject="supersedes" /></small>
          <span class="block font-mono text-xs text-fg-1">
            {{ shortId(proposedLineageForMemory.supersedes) }}
          </span>
        </li>
        <li>
          <small>{{ steps.record.eyebrow }}</small>
          <h3 class="chain-title">{{ steps.record.title }}</h3>
          <span class="block text-xs text-fg-3">
            Created {{ steps.record.createdLabel }} · updated {{ steps.record.updatedLabel }}
          </span>
        </li>
      </ol>
    </IxPanel>

    <div class="grid min-w-0 gap-4 lg:grid-cols-2">
      <IxPanel title="Merged from">
        <template #actions>
          <IxProposedChip subject="merge" />
        </template>

        <div v-if="proposedLineageForMemory?.mergedInto" class="flex flex-wrap items-center gap-2 text-xs">
          <span class="font-mono text-fg-1">{{ proposedLineageForMemory.mergedInto.slice(0, 8) }}…</span>
          <IxChip mono>merged in</IxChip>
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
        <p v-else class="text-xs text-fg-3">No merge recorded.</p>
      </IxPanel>

      <IxPanel title="Supersedes / superseded by">
        <dl class="flex flex-col gap-3">
          <div>
            <dt class="ix-label">Supersedes</dt>
            <dd class="mt-0.5 text-xs text-fg-2">
              <template v-if="proposedLineageForMemory?.supersedes">
                <span class="font-mono">{{ proposedLineageForMemory.supersedes.slice(0, 8) }}…</span>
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
              <span v-else class="text-fg-3">none</span>
            </dd>
          </div>
        </dl>
      </IxPanel>
    </div>

    <IxPanel title="Related" :sub="summary.edgesTruncated ? 'edge lists truncated to 20' : undefined">
      <div v-if="summary.replaces.length === 0 && summary.replacedBy.length === 0" class="flex flex-col gap-2">
        <p class="text-xs text-fg-3">No related memory recorded.</p>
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
  </div>
</template>

<style scoped>
.lineage-map {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr) minmax(0, 1fr);
  align-items: center;
  gap: 24px;
  margin: 0;
  padding: 22px 14px;
  background: radial-gradient(var(--ix-line) 1px, transparent 1px) center / 12px 12px var(--ix-canvas);
  border: 1px solid var(--ix-line);
  border-radius: 8px;
  font-size: 12px;
}

.origin,
.uses {
  position: relative;
  display: grid;
  gap: 10px;
  min-width: 0;
}

.record,
.lineage-map .origin > *,
.lineage-map .uses > * {
  position: relative;
  display: block;
  min-width: 0;
  overflow-wrap: anywhere;
  border: 1px solid var(--ix-line);
  padding: 11px;
  border-radius: 6px;
  background: var(--ix-surface);
  color: var(--ix-fg-1);
}

.record {
  background: var(--ix-raised);
  border-color: var(--ix-line-strong);
}

.lineage-link {
  display: block;
  color: var(--ix-fg-1);
  text-decoration: none;
}

.lineage-link:hover {
  text-decoration: underline;
}

.lineage-map .origin > *:has(.lineage-link:hover),
.uses > *:has(.lineage-link:hover) {
  background: var(--ix-raised);
  border-color: var(--ix-line-strong);
}

.lineage-map small {
  display: block;
  margin-bottom: 4px;
  color: var(--ix-fg-3);
}

.lineage-map .lineage-state {
  margin: 4px 0 0;
}

.record-id {
  display: block;
  font-size: 13px;
  color: var(--ix-fg-1);
}

.record::before,
.record::after,
.origin > *::after,
.uses > *::before {
  content: "";
  position: absolute;
  width: 13px;
  height: 1px;
  background: var(--ix-line-strong);
  top: 50%;
}

.record::before,
.uses > *::before {
  right: 100%;
}

.record::after,
.origin > *::after {
  left: 100%;
}

.origin::after,
.uses::before {
  content: "";
  position: absolute;
  top: 50%;
  width: 1px;
  height: 0;
  background: var(--ix-line-strong);
}

.origin::after {
  right: -12px;
}

.uses::before {
  left: -12px;
}

.origin:has(> :nth-child(2))::after,
.uses:has(> :nth-child(2))::before {
  top: 24%;
  height: 52%;
}

.uses:has(> :nth-child(3))::before {
  top: 15%;
  height: 70%;
}

.chain {
  list-style: none;
  margin: 0;
  padding: 0 0 0 8px;
}

.chain li {
  position: relative;
  min-width: 0;
  overflow-wrap: anywhere;
  padding: 0 0 22px 24px;
  border-left: 1px solid var(--ix-line-strong);
  font-size: 14px;
  color: var(--ix-fg-1);
}

.chain li:last-child {
  border: 0;
  padding-bottom: 0;
}

.chain li::before {
  content: "";
  position: absolute;
  left: -5px;
  top: 3px;
  width: 8px;
  height: 8px;
  border: 1px solid var(--ix-fg-2);
  border-radius: 50%;
  background: var(--ix-surface);
}

.chain li:last-child::before {
  background: var(--ix-fg-1);
}

.chain small,
.chain-link {
  display: block;
}

.chain small {
  margin-bottom: 4px;
  color: var(--ix-fg-3);
}

.chain-link {
  color: inherit;
  text-decoration: none;
}

.chain-link:hover {
  text-decoration: underline;
}

.chain-title {
  margin: 5px 0;
  font-size: 15px;
  font-weight: 550;
  color: var(--ix-fg-1);
}

@media (max-width: 1100px) {
  .lineage-map {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }

  .lineage-map *::before,
  .lineage-map *::after {
    display: none;
  }

  .lineage-map .record::before,
  .lineage-map .record::after {
    display: block;
    width: 1px;
    height: 15px;
    left: 50%;
    top: -15px;
  }

  .lineage-map .record::after {
    top: 100%;
  }
}
</style>
