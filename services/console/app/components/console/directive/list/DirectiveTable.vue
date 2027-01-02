<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import DirectiveNotExposedChip from "../DirectiveNotExposedChip.vue"
import {
  DIRECTIVE_OPTIONAL_COLUMNS,
  directiveColumnVisible,
  type DirectiveColumnId,
  type DirectiveGroup,
  type DirectiveRow,
} from "@/lib/directive-view"

/**
 * The Directives table (board 31).
 *
 * The board's seven columns in its order: Agent, Live, Injection, Versions,
 * Sessions 7 d, p95 on live version, Updated. Five are served by
 * `operator.directives.read.v1`; the two the contract cannot fill carry the
 * dashed not-exposed marker with the contract each would need, rather than a
 * dash or a zero.
 *
 * Rows come from `IxDataTable` (plan D4): a sticky 32px header, 36px rows, real
 * table semantics, and `j`/`k`/`Enter`/`Esc` when selectable. Grouping renders
 * one labelled table per group, because a group header inside the grid cannot be
 * a real `th` without breaking the column semantics.
 */
const props = withDefaults(
  defineProps<{
    groups: DirectiveGroup[]
    loading: boolean
    selectedId: string | null
    columns?: DirectiveColumnId[]
  }>(),
  {
    columns: () => DIRECTIVE_OPTIONAL_COLUMNS.map((column) => column.id),
  },
)

const emit = defineEmits<{
  select: [id: string]
  open: [id: string]
}>()

const baseColumns = [
  { key: "agent", header: "Agent", width: "18rem" },
  { key: "live", header: "Live", width: "6rem" },
  { key: "injection", header: "Injection", width: "9rem" },
  { key: "versions", header: "Versions", width: "6rem" },
  { key: "sessions", header: "Sessions, 7 d", width: "8rem" },
  { key: "latency", header: "p95 on live version", width: "10rem" },
  { key: "updated", header: "Updated", width: "8rem" },
] as const

const tableColumns = computed(() =>
  baseColumns.filter((column) => {
    if (column.key === "sessions") return directiveColumnVisible(props.columns, "sessions")
    if (column.key === "latency") return directiveColumnVisible(props.columns, "latency")
    return true
  }),
)

const skeletonRows = computed(() => Array.from({ length: 6 }, (_, index) => ({ id: `skeleton-${index}` })))

function rowKey(row: never): string {
  return (row as { id: string }).id
}
</script>

<template>
  <div class="flex min-w-0 flex-col">
    <section
      v-for="group in groups"
      :key="group.key"
      class="min-w-0"
      :aria-label="groups.length > 1 ? `${group.label} directives` : undefined"
    >
      <h3
        v-if="groups.length > 1"
        class="flex items-center gap-2 border-b border-line-subtle bg-surface px-4 py-1.5 text-xs font-medium text-fg-1"
      >
        {{ group.label }}
        <span class="font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
      </h3>

      <IxDataTable
        :columns="tableColumns"
        :rows="loading ? skeletonRows : group.rows"
        :label="groups.length > 1 ? `Directives grouped by ${group.label}` : 'Directives'"
        :row-key="rowKey"
        :selectable="!loading"
        :decorative-rows="loading"
        :selected-key="props.selectedId"
        max-height="calc(100dvh - 22rem)"
        yield-at-ends
        @update:selected-key="emit('select', $event ?? '')"
        @open="emit('open', ($event as DirectiveRow).id)"
      >
        <template #cell-agent="{ row }">
          <span v-if="loading" class="block h-3 w-40 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="flex min-w-0 items-center gap-2">
            <span
              class="flex size-5 shrink-0 items-center justify-center rounded-md border border-line-subtle bg-raised font-mono text-[0.625rem] font-semibold text-fg-2"
              aria-hidden="true"
            >
              {{ (row as DirectiveRow).agentName.slice(0, 1).toUpperCase() }}
            </span>
            <span class="truncate text-[0.84375rem] text-fg-1" :title="(row as DirectiveRow).agentSlug">
              {{ (row as DirectiveRow).agentName }}
            </span>
          </span>
        </template>

        <template #cell-live="{ row }">
          <span v-if="loading" class="block h-3 w-8 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else-if="!(row as DirectiveRow).isActive" class="text-xs text-fg-3">Inactive</span>
          <span v-else-if="(row as DirectiveRow).activeVersionNum === null" class="text-xs text-fg-3">
            None published
          </span>
          <span
            v-else
            class="font-mono text-xs text-fg-1"
            title="The pointer names this version; it is what a new session resolves to"
          >v{{ (row as DirectiveRow).activeVersionNum }}</span>
        </template>

        <template #cell-injection="{ row }">
          <span v-if="loading" class="block h-3 w-24 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="text-xs text-fg-2">{{ (row as DirectiveRow).injectionLabel }}</span>
        </template>

        <template #cell-versions="{ row }">
          <span v-if="loading" class="block h-3 w-6 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="font-mono text-xs tabular-nums text-fg-2">{{ (row as DirectiveRow).versionCount }}</span>
        </template>

        <template #cell-sessions>
          <DirectiveNotExposedChip
            label="Sessions"
            reason="the list contract carries counters, not usage"
            source="operator.directives.usage"
          />
        </template>

        <template #cell-latency>
          <DirectiveNotExposedChip
            label="p95"
            reason="no per-version percentile is served"
            source="operator.directives.version-metrics"
          />
        </template>

        <template #cell-updated="{ row }">
          <span v-if="loading" class="block h-3 w-12 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span
            v-else
            class="font-mono text-xs text-fg-3"
            :title="(row as DirectiveRow).updatedTitle"
          >{{ (row as DirectiveRow).updatedLabel }}</span>
        </template>
      </IxDataTable>
    </section>
  </div>
</template>
