<script setup lang="ts">
import { shallowRef } from "vue"
import IxBadge, { type IxBadgeTone } from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { PLATFORM_CONTRACT, PLATFORM_GAPS, type PlatformDependencyRow, type PlatformDependencyTone } from "@/lib/platform-view"

/**
 * Dependency health (board 38 `.panel` "Dependencies").
 *
 * Three states, and each one is a sentence rather than a blank table:
 *
 * - a read that did not resolve says "No dependency snapshot was read" and
 *   offers a re-read; nothing is substituted;
 * - a snapshot that resolved with no checks says so, because an empty report is
 *   not a healthy report;
 * - rows are the platform's own status words, paired with the meaning of each
 *   word so severity never rests on colour.
 *
 * Latency and role are the board's two extra columns. The contract carries
 * neither, so they are named once, below the table, instead of repeated as a
 * dash in every row.
 */
const props = defineProps<{
  rows: PlatformDependencyRow[]
  /** The snapshot resolved but came back with no checks. */
  resolved: boolean
  loading: boolean
  authIssue: boolean
}>()

const emit = defineEmits<{ retry: [] }>()

const tableColumns = shallowRef([
  { key: "dependency", header: "Dependency", width: "18rem" },
  { key: "state", header: "State", width: "9rem" },
  { key: "reported", header: "What the platform reported", width: "auto" },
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
    <div v-if="props.authIssue" class="flex flex-col gap-2 p-4">
      <p class="text-sm font-medium text-fg-1">Platform health needs an operator session that allows platform reads</p>
      <p class="text-xs leading-5 text-fg-3">
        The snapshot was refused, so no dependency is shown. An unverified session is never replaced with a sample report.
      </p>
      <div>
        <button type="button" class="ix-button-secondary" @click="emit('retry')">Re-read</button>
      </div>
    </div>

    <div v-else-if="props.loading && !props.resolved" class="flex flex-col gap-2 p-4" aria-busy="true" aria-live="polite">
      <p class="sr-only">Reading the platform snapshot</p>
      <span v-for="index in 6" :key="index" class="h-8 rounded bg-raised motion-safe:animate-pulse" />
    </div>

    <div v-else-if="!props.rows.length" class="flex flex-col gap-2 p-4">
      <p class="text-sm font-medium text-fg-1">
        {{ props.resolved ? "The snapshot reported no dependency checks" : "No dependency snapshot was read" }}
      </p>
      <p class="text-xs leading-5 text-fg-3">
        {{
          props.resolved
            ? "dependency_health came back empty. Every check the platform normally runs is unknown to this page, which is not the same as every check passing."
            : "operator.platform.health.v1 did not resolve for this session, so there is no status to list."
        }}
      </p>
      <div v-if="!props.resolved">
        <button type="button" class="ix-button-secondary" @click="emit('retry')">Re-read</button>
      </div>
    </div>

    <template v-else>
      <IxDataTable
        :columns="tableColumns"
        :rows="props.rows"
        label="Dependency status as reported"
        :row-key="rowKey"
        :row-tone="toneOf"
        tabindex="0"
      >
        <template #cell-dependency="{ row }">
          <span class="flex min-w-0 flex-col gap-px">
            <span class="truncate text-[0.84375rem] text-fg-1" :title="(row as PlatformDependencyRow).label">
              {{ (row as PlatformDependencyRow).label }}
            </span>
            <span class="truncate font-mono text-[0.6875rem] leading-4 text-fg-3">
              {{ (row as PlatformDependencyRow).code }}
            </span>
          </span>
        </template>
        <template #cell-state="{ row }">
          <span class="inline-flex items-center gap-2">
            <IxDot :tone="DOT_TONE[(row as PlatformDependencyRow).tone]" />
            <IxBadge :tone="BADGE_TONE[(row as PlatformDependencyRow).tone]">
              {{ (row as PlatformDependencyRow).statusLabel }}
            </IxBadge>
          </span>
        </template>
        <template #cell-reported="{ row }">
          <span class="text-xs leading-4 text-fg-3">{{ (row as PlatformDependencyRow).meaning }}</span>
        </template>
      </IxDataTable>

      <div class="flex flex-col gap-2 border-t border-line-subtle p-3">
        <IxNotExposed
          v-for="gap in PLATFORM_GAPS.filter((entry) => entry.label.startsWith('Per-dependency'))"
          :key="gap.label"
          :label="gap.label"
          :reason="gap.reason"
          :source="gap.source"
        />
        <p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.6875rem] leading-4 text-fg-3">
          <span>Status is the platform's own check word.</span>
          <span aria-hidden="true">·</span>
          <span class="font-mono">{{ PLATFORM_CONTRACT }}</span>
        </p>
      </div>
    </template>
  </IxPanel>
</template>
