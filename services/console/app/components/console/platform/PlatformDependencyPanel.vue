<script setup lang="ts">
import { shallowRef } from "vue"
import IxBadge, { type IxBadgeTone } from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { PlatformDependencyRow, PlatformDependencyTone } from "@/lib/platform-view"

/**
 * Dependency health (board 38 `.panel` "Dependencies").
 *
 * The board's five columns in its order — dot, Dependency, State, Latency, Role.
 * Latency is the board's own `—` because `operator.platform.health.v1` reports a
 * status word per dependency and no latency; Role is a fixed label for a
 * dependency the board names.
 *
 * Three read states, one clause each: a read that did not resolve keeps the
 * board's own "No dependency snapshot was read", an empty report says so, and a
 * resolved snapshot lists the platform's status words. A refused session is
 * answered by the verdict above the panel, not repeated here.
 */
const props = defineProps<{
  rows: PlatformDependencyRow[]
  /** The snapshot resolved but came back with no checks. */
  resolved: boolean
  loading: boolean
}>()

const emit = defineEmits<{ retry: [] }>()

const tableColumns = shallowRef([
  { key: "dependency", header: "Dependency", width: "1fr" },
  { key: "state", header: "State", width: "110px" },
  { key: "latency", header: "Latency", width: "110px" },
  { key: "role", header: "Role", width: "1fr" },
])

const BADGE_TONE: Record<PlatformDependencyTone, IxBadgeTone> = {
  ok: "ok",
  warn: "warn",
  crit: "crit",
  neutral: "neutral",
}

const DOT_TONE: Record<PlatformDependencyTone, "ok" | "warn" | "crit" | "neutral"> = {
  ok: "ok",
  warn: "warn",
  crit: "crit",
  neutral: "neutral",
}

const ROW_TONE: Record<PlatformDependencyTone, "ok" | "warn" | "crit" | undefined> = {
  ok: undefined,
  warn: "warn",
  crit: "crit",
  neutral: undefined,
}

function rowKey(row: never): string {
  return (row as PlatformDependencyRow).code
}

function toneOf(row: never): "ok" | "warn" | "crit" | undefined {
  return ROW_TONE[(row as PlatformDependencyRow).tone]
}
</script>

<template>
  <IxPanel title="Dependencies" sub="each reports its own state" flush>
    <div v-if="props.loading && !props.resolved" class="flex flex-col gap-2 p-4" aria-busy="true">
      <span v-for="index in 6" :key="index" class="h-8 rounded bg-raised motion-safe:animate-pulse" />
    </div>

    <div v-else-if="!props.rows.length" class="flex flex-col gap-2 p-4">
      <p class="text-sm font-medium text-fg-1">
        {{ props.resolved ? "No dependency checks reported" : "No dependency snapshot was read" }}
      </p>
      <div v-if="!props.resolved">
        <button type="button" class="ix-button-secondary" @click="emit('retry')">Re-read</button>
      </div>
    </div>

    <IxDataTable
      v-else
      :columns="tableColumns"
      :rows="props.rows"
      label="Dependencies"
      :row-key="rowKey"
      :row-tone="toneOf"
      tabindex="0"
    >
      <template #cell-dependency="{ row }">
        <span class="flex min-w-0 items-center gap-2.5">
          <IxDot :tone="DOT_TONE[(row as PlatformDependencyRow).tone]" />
          <span class="truncate text-fg-1" :title="(row as PlatformDependencyRow).label">
            {{ (row as PlatformDependencyRow).label }}
          </span>
        </span>
      </template>
      <template #cell-state="{ row }">
        <IxBadge :tone="BADGE_TONE[(row as PlatformDependencyRow).tone]">
          {{ (row as PlatformDependencyRow).statusLabel }}
        </IxBadge>
      </template>
      <template #cell-latency="{ row }">
        <span class="font-mono text-xs text-fg-2">{{ (row as PlatformDependencyRow).latency }}</span>
      </template>
      <template #cell-role="{ row }">
        <span class="truncate text-fg-3">{{ (row as PlatformDependencyRow).role }}</span>
      </template>
    </IxDataTable>
  </IxPanel>
</template>
