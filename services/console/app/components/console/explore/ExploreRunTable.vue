<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDot from "@/components/ix/IxDot.vue"
import { COMPLETENESS_MEANING, type ExploreColumnId, type ExploreRowGroup } from "@/lib/explore-view"

/**
 * The Explore table (board 12, responsive rule board 94).
 *
 * Real `<table>` semantics with a sticky header, a 2px status edge, and `j`/`k`
 * handled by the page so the table stays a table. Wide columns scroll inside the
 * panel and the status edge plus Trace stay pinned, which is the one rule board 94
 * adds for this surface.
 *
 * Every cell names its source: trace, agent, status, duration, evidence and time
 * come from `operator.trace-list.v1`. Model, recall and tools are not in that
 * contract, so those cells render the not-exposed dash and the panel states the
 * reason once above the table — a value per cell would have to be invented.
 */
const props = defineProps<{
  groups: ExploreRowGroup[]
  loading: boolean
  columns: ExploreColumnId[]
  selectedId: string | null
}>()

const emit = defineEmits<{ select: [id: string]; open: [id: string] }>()

const rows = computed(() => props.groups.flatMap((group) => group.rows))
const showModel = computed(() => props.columns.includes("model"))
const showRecall = computed(() => props.columns.includes("recall"))
const showTools = computed(() => props.columns.includes("tools"))
const columnCount = computed(
  () => 5 + (showModel.value ? 1 : 0) + (showRecall.value ? 1 : 0) + (showTools.value ? 1 : 0),
)

const TONE = { ok: "ok", warn: "warn", info: "info", memory: "memory", crit: "crit", neutral: "neutral" } as const

function onActivate(id: string, event: Event): void {
  const target = event.target
  if (target instanceof HTMLElement && target.closest("a, button")) return
  emit("select", id)
}

function onKey(event: KeyboardEvent, id: string): void {
  if (event.key === "Enter") {
    event.preventDefault()
    emit("open", id)
  }
}
</script>

<template>
  <div class="explore-table-scroll ix-scroll min-w-0 overflow-auto">
    <table class="explore-table w-full min-w-[74rem] table-fixed border-separate border-spacing-0">
      <caption class="sr-only">Runs in this organization</caption>
      <colgroup>
        <col class="w-6">
        <col class="w-[7.5rem]">
        <col>
        <col v-if="showModel" class="w-[10rem]">
        <col class="w-[7.5rem]">
        <col v-if="showRecall" class="w-[4rem]">
        <col v-if="showTools" class="w-[3.5rem]">
        <col class="w-[7.5rem]">
        <col class="w-[4rem]">
      </colgroup>
      <thead>
        <tr>
          <th scope="col" class="pin pin-edge"><span class="sr-only">Status</span></th>
          <th scope="col" class="pin pin-trace">Trace</th>
          <th scope="col">Agent</th>
          <th v-if="showModel" scope="col">Model</th>
          <th scope="col">Duration</th>
          <th v-if="showRecall" scope="col" data-align="right">Recall</th>
          <th v-if="showTools" scope="col" data-align="right">Tools</th>
          <th scope="col">Evidence</th>
          <th scope="col">At</th>
        </tr>
      </thead>
      <tbody>
        <template v-if="loading && rows.length === 0">
          <tr v-for="index in 8" :key="`skeleton-${index}`" aria-hidden="true">
            <td class="pin pin-edge"><span class="block size-2 animate-pulse rounded-full bg-raised" /></td>
            <td class="pin pin-trace"><span class="block h-3 w-16 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-2/3 animate-pulse rounded bg-raised" /></td>
            <td v-if="showModel"><span class="block h-3 w-20 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-16 animate-pulse rounded bg-raised" /></td>
            <td v-if="showRecall"><span class="ml-auto block h-3 w-4 animate-pulse rounded bg-raised" /></td>
            <td v-if="showTools"><span class="ml-auto block h-3 w-4 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-16 animate-pulse rounded bg-raised" /></td>
            <td><span class="block h-3 w-10 animate-pulse rounded bg-raised" /></td>
          </tr>
        </template>
        <template v-else>
          <template v-for="group in groups" :key="group.key">
            <tr v-if="groups.length > 1 && group.label" class="explore-group">
              <th scope="colgroup" :colspan="columnCount">
                {{ group.label }}
                <span class="font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
              </th>
            </tr>
            <tr
              v-for="row in group.rows"
              :key="row.id"
              :data-run-row="row.id"
              :data-selected="selectedId === row.id ? 'true' : undefined"
              :tabindex="selectedId === row.id ? 0 : -1"
              @click="onActivate(row.id, $event)"
              @focus="emit('select', row.id)"
              @keydown="onKey($event, row.id)"
            >
              <td class="pin pin-edge">
                <IxDot :tone="row.status === 'error' ? 'crit' : 'ok'" :label="row.status === 'error' ? 'Error' : 'Ok'" />
              </td>
              <td class="pin pin-trace font-mono text-xs">
                <NuxtLink
                  :to="`/explore/r/${encodeURIComponent(row.id)}`"
                  class="ix-link"
                  :title="row.id"
                  :aria-current="selectedId === row.id ? 'true' : undefined"
                >
                  {{ row.shortId }}
                </NuxtLink>
                <span v-if="row.traceId" class="block truncate text-[0.6875rem] text-fg-3" :title="row.traceId">
                  {{ row.traceId }}
                </span>
              </td>
              <td class="min-w-0">
                <span class="block truncate">
                  <template v-if="row.agentName">{{ row.agentName }}</template>
                  <template v-else-if="row.agentId">
                    <span class="font-mono text-[0.6875rem] text-fg-3">{{ row.agentId.slice(0, 8) }}</span>
                  </template>
                  <span v-else class="text-fg-3">—</span>
                </span>
              </td>
              <td v-if="showModel" class="not-exposed" title="Model is not in operator.trace-list.v1">—</td>
              <td>
                <span class="flex items-center gap-2">
                  <span class="duration-bar" aria-hidden="true">
                    <i :style="{ width: `${Math.round(row.durationShare * 100)}%` }" :data-tone="row.status === 'error' ? 'crit' : 'neutral'" />
                  </span>
                  <span class="font-mono text-xs tabular-nums">{{ row.durationLabel }}</span>
                </span>
              </td>
              <td v-if="showRecall" class="not-exposed" data-align="right" title="Recall is not in operator.trace-list.v1">—</td>
              <td v-if="showTools" class="not-exposed" data-align="right" title="Tool counts are not in operator.trace-list.v1">—</td>
              <td>
                <IxBadge :tone="TONE[row.completenessTone]" :title="COMPLETENESS_MEANING[row.completeness]">
                  {{ row.completenessLabel }}
                </IxBadge>
              </td>
              <td class="font-mono text-xs text-fg-3">{{ row.atLabel }}</td>
            </tr>
          </template>
        </template>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.explore-table {
  font-size: 0.84375rem;
}

.explore-table thead th {
  position: sticky;
  top: 0;
  z-index: 2;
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

.explore-table thead th.pin {
  z-index: 4;
}

.explore-table tbody td {
  height: var(--ix-table-row-height);
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.5rem;
  vertical-align: middle;
  color: var(--ix-fg-2);
  white-space: nowrap;
}

.explore-table tbody td.pin {
  position: sticky;
  z-index: 1;
  background: var(--ix-surface);
}

.explore-table tbody td.pin-edge {
  left: 0;
  width: 1.5rem;
}

.explore-table tbody td.pin-trace {
  left: 1.5rem;
  box-shadow: inset -1px 0 0 var(--ix-line-subtle);
}

.explore-table tbody tr:last-child td {
  border-bottom: 0;
}

.explore-table tbody tr:hover td {
  background: var(--ix-raised);
}

.explore-table tbody tr[data-selected="true"] td {
  background: color-mix(in srgb, var(--ix-oxide) 7%, var(--ix-surface));
}

.explore-table tbody tr[data-selected="true"] td.pin-edge {
  box-shadow: inset 2px 0 0 var(--ix-oxide);
}

.explore-table tbody tr:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.explore-table tbody tr[data-run-row] {
  cursor: pointer;
}

.explore-table tbody td[data-align="right"],
.explore-table thead th[data-align="right"] {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.explore-table tbody td.not-exposed {
  color: var(--ix-fg-off);
  text-align: center;
}

.explore-table tbody tr.explore-group th {
  height: 2rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0 0.5rem;
  background: var(--ix-raised);
  color: var(--ix-fg-2);
  text-align: left;
  font-size: 0.75rem;
  font-weight: 500;
}

.duration-bar {
  display: inline-block;
  width: 2.75rem;
  height: 4px;
  flex: none;
  border-radius: 2px;
  background: var(--ix-raised);
}

.duration-bar > i {
  display: block;
  height: 100%;
  border-radius: 2px;
  background: var(--ix-fg-3);
}

.duration-bar > i[data-tone="crit"] {
  background: var(--ix-crit);
}
</style>
