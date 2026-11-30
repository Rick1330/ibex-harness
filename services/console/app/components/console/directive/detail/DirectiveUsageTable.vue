<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { usageRows, type DirectiveUsageRow } from "@/lib/directive-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * Analysed usage by version (board 31's right column, live half).
 *
 * The rows are `operator.directives.get.v1 · usage`: a version, the sessions that
 * resolved to it in the window, the last session, and whether the pointer names
 * it. A session keeps the version it resolved at start, so an older version can
 * still serve traffic after a rollback — that is the expected shape, not drift.
 */
const props = defineProps<{ detail: PublicOperatorDirectiveDetail }>()

const rows = computed(() => usageRows(props.detail))
const total = computed(() => props.detail.usage_total_sessions)

const columns = [
  { key: "version", header: "Version", width: "6rem" },
  { key: "sessions", header: "Sessions", width: "7rem" },
  { key: "share", header: "Share", width: "6rem" },
  { key: "last", header: "Last session" },
  { key: "pointer", header: "Pointer", width: "7rem" },
]

function rowKey(row: never): string {
  return (row as DirectiveUsageRow).key
}
</script>

<template>
  <IxPanel
    title="Usage by version"
    :sub="`${formatGovernNumber(total)} sessions · window ${detail.usage_range}`"
    flush
  >
    <IxDataTable :columns="columns" :rows="rows" label="Directive usage by version" :row-key="rowKey" max-height="20rem">
      <template #cell-version="{ row }">
        <span class="font-mono text-xs text-fg-1">{{ (row as DirectiveUsageRow).versionLabel }}</span>
      </template>
      <template #cell-sessions="{ row }">
        <span class="font-mono text-xs tabular-nums text-fg-2">{{ (row as DirectiveUsageRow).sessionsLabel }}</span>
      </template>
      <template #cell-share="{ row }">
        <span class="font-mono text-xs tabular-nums text-fg-3">{{ (row as DirectiveUsageRow).shareLabel }}</span>
      </template>
      <template #cell-last="{ row }">
        <span class="text-xs text-fg-2" :title="(row as DirectiveUsageRow).lastSessionTitle">
          {{ (row as DirectiveUsageRow).lastSessionLabel }}
        </span>
      </template>
      <template #cell-pointer="{ row }">
        <span v-if="(row as DirectiveUsageRow).isCurrent" class="text-xs font-medium text-ok">Current</span>
        <span v-else class="text-xs text-fg-3">Earlier</span>
      </template>
      <template #empty>
        <span class="text-xs text-fg-3">No session in this window resolved to a version of this directive.</span>
      </template>
    </IxDataTable>
  </IxPanel>
</template>
