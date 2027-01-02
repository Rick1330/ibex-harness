<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import IxDot from "@/components/ix/IxDot.vue"
import {
  COMPLETENESS_MEANING,
  type ExploreColumnId,
  type ExploreRowGroup,
  type ExploreRunRow,
} from "@/lib/explore-view"

/**
 * The Explore table (board 12, responsive rule board 94).
 *
 * Rows come from `IxDataTable`: a real grid with a sticky header, the standard
 * density, selection/open/escape keyboard semantics, and the shared table/card
 * reflow. `j`/`k` at page level defer to the grid while it holds focus.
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

const emit = defineEmits<{ select: [id: string | null]; open: [id: string] }>()

const rows = computed(() => props.groups.flatMap((group) => group.rows))
const skeleton = computed(() => props.loading && rows.value.length === 0)
const showModel = computed(() => props.columns.includes("model"))
const showRecall = computed(() => props.columns.includes("recall"))
const showTools = computed(() => props.columns.includes("tools"))

const tableColumns = computed<IxTableColumn<never>[]>(() => {
  const list: IxTableColumn<never>[] = [
    { key: "status", header: "Status", width: "2rem", srOnlyHeader: true },
    { key: "trace", header: "Trace", width: "7.5rem" },
    { key: "agent", header: "Agent" },
  ]
  if (showModel.value) list.push({ key: "model", header: "Model", width: "10rem" })
  list.push({ key: "duration", header: "Duration", width: "8rem" })
  if (showRecall.value) list.push({ key: "recall", header: "Recall", width: "4.5rem", align: "right" })
  if (showTools.value) list.push({ key: "tools", header: "Tools", width: "4rem", align: "right" })
  list.push(
    { key: "evidence", header: "Evidence", width: "7.5rem" },
    { key: "at", header: "At", width: "8rem" },
  )
  return list
})

const skeletonRows = Array.from({ length: 8 }, (_, index) => ({ id: `skeleton-${index}` }))

const tableGroups = computed<ExploreRowGroup[]>(() =>
  skeleton.value ? [{ key: "loading", label: "", rows: [] }] : props.groups,
)

function exploreRowKey(row: never): string {
  return (row as { id: string }).id
}

const TONE = { ok: "ok", warn: "warn", info: "info", memory: "memory", crit: "crit", neutral: "neutral" } as const
</script>

<template>
  <div class="flex min-w-0 flex-col">
    <section
      v-for="group in tableGroups"
      :key="group.key"
      class="min-w-0"
      :aria-label="tableGroups.length > 1 && group.label ? `${group.label} runs` : undefined"
    >
      <h3
        v-if="tableGroups.length > 1 && group.label"
        class="flex items-center gap-2 border-b border-line-subtle bg-surface px-4 py-1.5 text-xs font-medium text-fg-1"
      >
        {{ group.label }}
        <span class="font-mono text-[0.6875rem] text-fg-3">{{ group.rows.length }}</span>
      </h3>

      <IxDataTable
        :columns="tableColumns"
        :rows="skeleton ? skeletonRows : group.rows"
        :label="tableGroups.length > 1 && group.label ? `Runs in this organization grouped by ${group.label}` : 'Runs in this organization'"
        :row-key="exploreRowKey"
        :selectable="!skeleton"
        :decorative-rows="skeleton"
        :selected-key="selectedId"
        title-key="trace"
        min-width="74rem"
        yield-at-ends
        @update:selected-key="(key) => emit('select', key)"
        @open="(row) => emit('open', (row as ExploreRunRow).id)"
      >
        <template #cell-status="{ row }">
          <span v-if="skeleton" class="block size-2 animate-pulse rounded-full bg-raised" aria-hidden="true" />
          <IxDot
            v-else
            :tone="(row as ExploreRunRow).status === 'error' ? 'crit' : 'ok'"
            :label="(row as ExploreRunRow).status === 'error' ? 'Error' : 'Ok'"
          />
        </template>

        <template #cell-trace="{ row }">
          <span v-if="skeleton" class="block h-3 w-16 animate-pulse rounded bg-raised" aria-hidden="true" />
          <template v-else>
            <NuxtLink
              :to="`/explore/r/${encodeURIComponent((row as ExploreRunRow).id)}`"
              class="ix-link"
              :title="(row as ExploreRunRow).id"
              :aria-current="selectedId === (row as ExploreRunRow).id ? 'true' : undefined"
            >
              {{ (row as ExploreRunRow).shortId }}
            </NuxtLink>
            <span
              v-if="(row as ExploreRunRow).traceId"
              class="block truncate text-[0.6875rem] text-fg-3"
              :title="(row as ExploreRunRow).traceId"
            >
              {{ (row as ExploreRunRow).traceId }}
            </span>
          </template>
        </template>

        <template #cell-agent="{ row }">
          <span v-if="skeleton" class="block h-3 w-2/3 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="block truncate">
            <template v-if="(row as ExploreRunRow).agentName">{{ (row as ExploreRunRow).agentName }}</template>
            <template v-else-if="(row as ExploreRunRow).agentId">
              <span class="font-mono text-[0.6875rem] text-fg-3">{{ (row as ExploreRunRow).agentId?.slice(0, 8) }}</span>
            </template>
            <span v-else class="text-fg-3">—</span>
          </span>
        </template>

        <template #cell-model>
          <span v-if="skeleton" class="block h-3 w-20 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="not-exposed block text-center" title="Model is not in operator.trace-list.v1">—</span>
        </template>

        <template #cell-duration="{ row }">
          <span v-if="skeleton" class="block h-3 w-16 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="flex items-center gap-2">
            <span class="duration-bar" aria-hidden="true">
              <i
                :style="{ width: `${Math.round((row as ExploreRunRow).durationShare * 100)}%` }"
                :data-tone="(row as ExploreRunRow).status === 'error' ? 'crit' : 'neutral'"
              />
            </span>
            <span class="font-mono text-xs tabular-nums">{{ (row as ExploreRunRow).durationLabel }}</span>
          </span>
        </template>

        <template #cell-recall>
          <span v-if="skeleton" class="ml-auto block h-3 w-4 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="not-exposed block text-center" title="Recall is not in operator.trace-list.v1">—</span>
        </template>

        <template #cell-tools>
          <span v-if="skeleton" class="ml-auto block h-3 w-4 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="not-exposed block text-center" title="Tool counts are not in operator.trace-list.v1">—</span>
        </template>

        <template #cell-evidence="{ row }">
          <span v-if="skeleton" class="block h-3 w-16 animate-pulse rounded bg-raised" aria-hidden="true" />
          <IxBadge
            v-else
            :tone="TONE[(row as ExploreRunRow).completenessTone]"
            :title="COMPLETENESS_MEANING[(row as ExploreRunRow).completeness]"
          >
            {{ (row as ExploreRunRow).completenessLabel }}
          </IxBadge>
        </template>

        <template #cell-at="{ row }">
          <span v-if="skeleton" class="block h-3 w-10 animate-pulse rounded bg-raised" aria-hidden="true" />
          <span v-else class="font-mono text-xs text-fg-3">{{ (row as ExploreRunRow).atLabel }}</span>
        </template>
      </IxDataTable>
    </section>
  </div>
</template>

<style scoped>
.not-exposed {
  color: var(--ix-fg-off);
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
