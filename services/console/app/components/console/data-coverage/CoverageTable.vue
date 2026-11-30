<script setup lang="ts">
import { shallowRef } from "vue"
import IxBadge, { type IxBadgeTone } from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import type { CoverageRow, CoverageRowTone } from "@/lib/coverage-view"

/**
 * The coverage matrix (board 39).
 *
 * The board's four columns in its order: Contract, State, Used by, Registry. A
 * row's state is the only claim it makes; the gap rows are tinted and also carry
 * the words "not served" or "preview", so colour is never the only signal.
 */
defineProps<{ rows: CoverageRow[]; loading: boolean }>()

const tableColumns = shallowRef([
  { key: "contract", header: "Contract", width: "22rem" },
  { key: "state", header: "State", width: "8rem" },
  { key: "usedBy", header: "Used by", width: "auto" },
  { key: "registry", header: "Registry", width: "7rem" },
])

const BADGE_TONE: Record<CoverageRowTone, IxBadgeTone> = {
  ok: "ok",
  warn: "warn",
  neutral: "neutral",
}

const ROW_TONE: Record<CoverageRowTone, "ok" | "warn" | "crit" | undefined> = {
  ok: undefined,
  warn: "warn",
  neutral: undefined,
}

const skeletonRows = Array.from({ length: 10 }, (_, index) => ({ contract: `skeleton-${index}` })) as unknown as CoverageRow[]

function rowKey(row: never): string {
  return (row as CoverageRow).contract
}

function toneOf(row: never): "ok" | "warn" | "crit" | undefined {
  return ROW_TONE[(row as CoverageRow).tone]
}
</script>

<template>
  <IxDataTable
    :columns="tableColumns"
    :rows="loading ? skeletonRows : rows"
    label="Contracts and their coverage"
    :row-key="rowKey"
    :row-tone="toneOf"
    tabindex="0"
    empty-label="The registry carries no contract rows"
  >
    <template #cell-contract="{ row }">
      <span v-if="loading" class="block h-3 w-56 rounded bg-raised motion-safe:animate-pulse" aria-hidden="true" />
      <span v-else class="font-mono text-xs text-fg-1">{{ (row as CoverageRow).contract }}</span>
    </template>
    <template #cell-state="{ row }">
      <span v-if="loading" class="block h-4 w-16 rounded bg-raised motion-safe:animate-pulse" aria-hidden="true" />
      <IxBadge
        v-else
        :tone="BADGE_TONE[(row as CoverageRow).tone]"
        :dashed="(row as CoverageRow).state === 'not-served'"
      >
        {{ (row as CoverageRow).stateLabel }}
      </IxBadge>
    </template>
    <template #cell-usedBy="{ row }">
      <span v-if="loading" class="block h-3 w-40 rounded bg-raised motion-safe:animate-pulse" aria-hidden="true" />
      <span v-else class="text-xs text-fg-2">{{ (row as CoverageRow).usedBy }}</span>
    </template>
    <template #cell-registry="{ row }">
      <span v-if="loading" class="block h-3 w-12 rounded bg-raised motion-safe:animate-pulse" aria-hidden="true" />
      <span v-else class="font-mono text-[0.6875rem] text-fg-3">{{ (row as CoverageRow).registryLabel }}</span>
    </template>
  </IxDataTable>
</template>
