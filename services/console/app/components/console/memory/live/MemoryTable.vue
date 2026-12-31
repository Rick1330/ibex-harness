<script setup lang="ts">
import { computed } from "vue"
import { useBreakpoint } from "@/composables/useBreakpoint"
import MemoryContentCell from "@/components/console/memory/list/MemoryContentCell.vue"
import {
  MEMORY_STATUS_LABELS,
  memoryColumnVisible,
  memoryRowControlTarget,
  memoryRowKeyIntent,
  type MemoryColumnId,
} from "@/lib/memory-list"
import { shortId } from "@/lib/session-list"
import type { MemoryGroup, MemoryRow } from "@/lib/memory-view"

/**
 * The Memories table (board 20).
 *
 * Real `<table>` semantics: a row is a `tr[data-memory-row]`, columns are `th`,
 * the status edge is a dot *and* a word (never colour alone), and the selected
 * row marks itself with `data-selected`. The eight required columns are always
 * present, `Content tokens` among them; `Tags` is opt-in, so the default table
 * matches the board exactly.
 *
 * Every cell names its source: id, category, status, agent, source, confidence,
 * retrieval count and created time come from `operator.memories.read.v1`; the
 * remembered text comes from the proposed memory contract and is marked in the
 * cell.
 *
 * Board 94: below 1280 the same records render as cards and the table is not in
 * the DOM at the same time. The remembered text leads — title and snippet first
 * — and every other column becomes a labelled `label: value` field.
 */
const props = defineProps<{
  groups: MemoryGroup[]
  loading: boolean
  columns: MemoryColumnId[]
  returnTo: string
  selectedId: string | null
}>()

const emit = defineEmits<{ select: [id: string]; focus: [id: string]; open: [id: string] }>()

const { listShape } = useBreakpoint()
const isCards = computed(() => listShape.value === "cards")
const showTokens = computed(() => memoryColumnVisible(props.columns, "tokens"))
const showTags = computed(() => memoryColumnVisible(props.columns, "tags"))
const columnCount = computed(() => 8 + (showTokens.value ? 1 : 0) + (showTags.value ? 1 : 0))
const rows = computed(() => props.groups.flatMap((group) => group.rows))

function agentHref(row: MemoryRow): string {
  return `/agents/${encodeURIComponent(row.agentId)}?return=${encodeURIComponent(props.returnTo)}`
}

function statusDot(status: MemoryRow["status"]): string {
  if (status === "active") return "bg-ok"
  if (status === "quarantined") return "bg-warn"
  if (status === "deleted") return "bg-crit"
  return "bg-fg-off"
}

function onRowClick(id: string, event: MouseEvent): void {
  if (memoryRowControlTarget(event.target)) return
  emit("select", id)
}

function onRowKeydown(id: string, event: KeyboardEvent): void {
  const intent = memoryRowKeyIntent(event.key, event.target)
  if (intent === null) return
  event.preventDefault()
  event.stopPropagation()
  if (intent === "open") emit("open", id)
  else emit("select", id)
}
</script>

<template>
  <div v-if="isCards" class="memory-cards" role="list" aria-label="Memories">
    <div
      v-for="row in rows"
      :key="row.id"
      class="memory-card"
      role="listitem"
      tabindex="0"
      :data-memory-row="row.id"
      :data-selected="selectedId === row.id ? 'true' : undefined"
      :aria-current="selectedId === row.id ? 'true' : undefined"
      @click="onRowClick(row.id, $event)"
      @keydown="onRowKeydown(row.id, $event)"
    >
      <div class="memory-card-title">
        <MemoryContentCell :row="row" :return-to="returnTo" />
      </div>

      <dl class="memory-card-fields">
        <div class="memory-card-field">
          <dt>Category</dt>
          <dd>{{ row.category }}</dd>
        </div>
        <div class="memory-card-field">
          <dt>Status</dt>
          <dd>
            <span class="inline-flex items-center gap-1.5">
              <span class="block size-[7px] shrink-0 rounded-full" :class="statusDot(row.status)" aria-hidden="true" />
              <span>{{ MEMORY_STATUS_LABELS[row.status] }}</span>
            </span>
          </dd>
        </div>
        <div class="memory-card-field">
          <dt>Agent</dt>
          <dd>
            <NuxtLink
              v-if="row.agentName"
              :to="agentHref(row)"
              class="font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline"
              @click.stop
            >
              {{ row.agentName }}
            </NuxtLink>
            <span v-else class="font-mono text-xs text-fg-2">{{ shortId(row.agentId) }}</span>
          </dd>
        </div>
        <div class="memory-card-field">
          <dt>Extracted from</dt>
          <dd class="font-mono text-[0.6875rem]">{{ row.extractedFrom }}</dd>
        </div>
        <div class="memory-card-field">
          <dt>Confidence</dt>
          <dd class="font-mono tabular-nums">{{ row.confidenceLabel }}</dd>
        </div>
        <div class="memory-card-field">
          <dt>Retrieved</dt>
          <dd>
            <span class="block font-mono tabular-nums">{{ row.retrievalLabel }}</span>
            <span class="block text-[0.625rem] leading-4 text-fg-3">
              {{ row.neverRetrieved ? "never" : `last ${row.lastRetrievedLabel}` }}
            </span>
          </dd>
        </div>
        <div class="memory-card-field">
          <dt>Created</dt>
          <dd class="font-mono">{{ row.createdAtLabel }}</dd>
        </div>
        <div v-if="showTokens" class="memory-card-field">
          <dt>Content tokens</dt>
          <dd class="font-mono tabular-nums">{{ row.contentTokens }}</dd>
        </div>
        <div v-if="showTags" class="memory-card-field">
          <dt>Tags</dt>
          <dd>
            <span v-if="row.tags.length" class="flex flex-wrap items-center gap-1">
              <span
                v-for="tag in row.tags"
                :key="tag"
                class="inline-flex h-4 items-center rounded border border-line bg-raised px-1 font-mono text-[0.625rem] leading-none text-fg-3"
              >#{{ tag }}</span>
            </span>
            <span v-else class="text-fg-3">none</span>
          </dd>
        </div>
      </dl>
    </div>
    <p v-if="rows.length === 0" class="memory-card-empty">No memories on this page.</p>
  </div>

  <div v-else class="memory-table-scroll ix-scroll min-w-0 overflow-auto">
    <table class="memory-table w-full min-w-[78rem] table-fixed border-separate border-spacing-0">
      <caption class="sr-only">
        Metadata-only memory index for this organization. Category, status, agent, source, confidence, retrieval count
        and created time come from operator.memories.read.v1. Remembered text comes from a proposed memory contract with
        no served route and is marked proposed.
      </caption>
      <colgroup>
        <col>
        <col class="w-[7rem]">
        <col class="w-[7.5rem]">
        <col class="w-[10rem]">
        <col class="w-[9.5rem]">
        <col class="w-[6rem]">
        <col class="w-[5.5rem]">
        <col class="w-[6.5rem]">
        <col v-if="showTokens" class="w-[7rem]">
        <col v-if="showTags" class="w-[9rem]">
      </colgroup>
      <thead>
        <tr>
          <th scope="col">Memory</th>
          <th scope="col">Category</th>
          <th scope="col">Status</th>
          <th scope="col">Agent</th>
          <th scope="col">Extracted from</th>
          <th scope="col" data-align="right">Confidence</th>
          <th scope="col" data-align="right">Retrieved</th>
          <th scope="col">Created</th>
          <th v-if="showTokens" scope="col" data-align="right">Content tokens</th>
          <th v-if="showTags" scope="col">Tags</th>
        </tr>
      </thead>

      <tbody>
        <template v-if="loading">
          <tr v-for="index in 6" :key="`skeleton-${index}`" aria-hidden="true">
            <td>
              <span class="mb-1 block h-3 w-3/5 animate-pulse rounded bg-raised" />
              <span class="block h-2.5 w-2/5 animate-pulse rounded bg-raised" />
            </td>
            <td><span class="block h-3 w-16 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-16 animate-pulse rounded bg-raised" /></td>
            <td>
              <span class="mb-1 block h-3 w-4/5 animate-pulse rounded bg-raised" />
              <span class="block h-2.5 w-3/5 animate-pulse rounded bg-raised" />
            </td>
            <td><span class="block h-3 w-4/5 animate-pulse rounded bg-raised" /></td>
            <td data-align="right"><span class="ml-auto block h-3 w-8 animate-pulse rounded bg-raised" /></td>
            <td data-align="right"><span class="ml-auto block h-3 w-6 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-14 animate-pulse rounded bg-raised" /></td>
            <td v-if="showTokens" data-align="right"><span class="ml-auto block h-3 w-8 animate-pulse rounded bg-raised" /></td>
            <td v-if="showTags"><span class="block h-3 w-20 animate-pulse rounded bg-raised" /></td>
          </tr>
        </template>

        <template v-else>
          <template v-for="group in groups" :key="group.key">
            <tr v-if="groups.length > 1" class="memory-group">
              <th scope="colgroup" :colspan="columnCount">
                <span class="text-xs font-medium text-fg-1">{{ group.label }}</span>
                <span class="ml-2 font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
              </th>
            </tr>
            <tr
              v-for="row in group.rows"
              :key="row.id"
              :data-memory-row="row.id"
              :data-selected="selectedId === row.id ? 'true' : undefined"
              :tabindex="selectedId === row.id ? 0 : -1"
              @click="onRowClick(row.id, $event)"
              @focus="emit('focus', row.id)"
              @keydown="onRowKeydown(row.id, $event)"
            >
              <td class="relative overflow-hidden !pl-2">
                <span
                  v-if="row.status === 'quarantined' || row.status === 'deleted'"
                  class="absolute inset-y-0 left-0 w-0.5"
                  :class="row.status === 'deleted' ? 'bg-crit' : 'bg-warn'"
                  aria-hidden="true"
                />
                <MemoryContentCell :row="row" :return-to="returnTo" />
              </td>

              <td class="!whitespace-normal text-xs text-fg-2">{{ row.category }}</td>

              <td>
                <span class="inline-flex items-center gap-1.5">
                  <span class="block size-[7px] shrink-0 rounded-full" :class="statusDot(row.status)" aria-hidden="true" />
                  <span class="text-[0.6875rem] leading-none text-fg-2">{{ MEMORY_STATUS_LABELS[row.status] }}</span>
                </span>
              </td>

              <td>
                <span class="flex min-w-0 flex-col gap-0.5">
                  <NuxtLink
                    v-if="row.agentName"
                    :to="agentHref(row)"
                    class="truncate text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    :title="row.agentName"
                  >
                    {{ row.agentName }}
                  </NuxtLink>
                  <span v-else class="truncate font-mono text-xs text-fg-2" :title="row.agentId">
                    {{ shortId(row.agentId) }}
                  </span>
                  <span class="truncate font-mono text-[0.6875rem] leading-4 text-fg-3" :title="row.agentId">
                    {{ row.agentSecondary }}
                  </span>
                </span>
              </td>

              <td class="!whitespace-normal">
                <span class="block truncate font-mono text-[0.6875rem] leading-4 text-fg-2" :title="row.sessionId ?? row.sourceLabel">
                  {{ row.extractedFrom }}
                </span>
              </td>

              <td data-align="right" class="font-mono text-xs tabular-nums">{{ row.confidenceLabel }}</td>

              <td data-align="right" class="whitespace-nowrap">
                <span class="block font-mono text-xs tabular-nums">{{ row.retrievalLabel }}</span>
                <span class="block text-[0.625rem] leading-4 text-fg-3">
                  {{ row.neverRetrieved ? "never" : `last ${row.lastRetrievedLabel}` }}
                </span>
              </td>

              <td class="font-mono text-xs whitespace-nowrap">
                <span :title="row.createdAt">{{ row.createdAtLabel }}</span>
              </td>

              <td v-if="showTokens" data-align="right" class="font-mono text-xs tabular-nums">
                {{ row.contentTokens }}
              </td>

              <td v-if="showTags" class="!whitespace-normal">
                <span v-if="row.tags.length" class="flex flex-wrap items-center gap-1">
                  <span
                    v-for="tag in row.tags"
                    :key="tag"
                    class="inline-flex h-4 items-center rounded border border-line bg-raised px-1 font-mono text-[0.625rem] leading-none text-fg-3"
                  >#{{ tag }}</span>
                </span>
                <span v-else class="text-xs text-fg-3">none</span>
              </td>
            </tr>
          </template>
        </template>
      </tbody>
    </table>
  </div>

  <span v-if="loading" class="sr-only" role="status">Reading the memory index…</span>
  <span v-else-if="rows.length === 0" class="sr-only">No memories on this page.</span>
</template>

<style scoped>
/* Board 94 card shape. Same record, same sources, one column. */
.memory-cards {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  padding: 0.5rem;
}

.memory-card {
  position: relative;
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  border: 1px solid var(--ix-line-subtle);
  border-radius: 8px;
  padding: 0.625rem 0.75rem;
  background: var(--ix-surface);
}

.memory-card[data-selected="true"] {
  background: color-mix(in srgb, var(--ix-oxide) 7%, var(--ix-surface));
  box-shadow: inset 2px 0 0 var(--ix-oxide);
}

.memory-card:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}

.memory-card-title {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.25rem;
}

.memory-card-fields {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.125rem;
  margin: 0;
  border-top: 1px solid var(--ix-line-subtle);
  padding-top: 0.375rem;
}

.memory-card-field {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 0.5rem;
  font-size: 0.8125rem;
  line-height: 1.25rem;
}

.memory-card-field dt {
  flex: none;
  min-width: 5.5rem;
  color: var(--ix-fg-3);
}

.memory-card-field dt::after {
  content: ":";
}

.memory-card-field dd {
  min-width: 0;
  overflow-wrap: anywhere;
  margin: 0;
  color: var(--ix-fg-2);
}

.memory-card-empty {
  border: 1px dashed var(--ix-line-strong);
  border-radius: 8px;
  padding: 1.5rem 0.75rem;
  color: var(--ix-fg-3);
  text-align: center;
}

.memory-table {
  font-size: 0.84375rem;
}

.memory-table thead th {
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

.memory-table thead th[data-align="right"],
.memory-table tbody td[data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.memory-table tbody td {
  height: 3.375rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.5rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
}

.memory-table tbody tr:last-child td {
  border-bottom: 0;
}

.memory-table tbody tr[data-memory-row] {
  cursor: default;
  transition: background-color 120ms ease;
}

.memory-table tbody tr[data-memory-row]:hover {
  background: var(--ix-raised);
}

.memory-table tbody tr[data-memory-row]:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.memory-table tbody tr[data-selected="true"] {
  background: color-mix(in srgb, var(--ix-oxide) 7%, var(--ix-surface));
}

.memory-table tbody tr[data-selected="true"]:hover {
  background: color-mix(in srgb, var(--ix-oxide) 10%, var(--ix-surface));
}

.memory-table tbody tr[data-selected="true"] td:first-child {
  box-shadow: inset 2px 0 0 var(--ix-oxide);
}

.memory-table tbody tr.memory-group th {
  height: 2rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0 0.5rem;
  background: var(--ix-raised);
  text-align: left;
}
</style>
