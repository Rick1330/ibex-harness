<script setup lang="ts">
import { computed } from "vue"
import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"
import IxDataTable, { type IxTableColumn } from "@/components/ix/IxDataTable.vue"
import GovernEmptyState from "@/components/console/govern/primitives/GovernEmptyState.vue"
import GovernPendingData from "@/components/console/govern/primitives/GovernPendingData.vue"
import { formatDuration } from "@/lib/format"
import { formatGovernNumber, formatGovernStampMillis } from "@/lib/govern-format"
import { EXPLORE_TRACE_DETAIL_CONTRACT } from "@/lib/explore-view"

const props = defineProps<{ detail: PublicOperatorTraceDetail }>()

type ToolRow = PublicOperatorTraceDetail["tools"][number]

const tools = computed(() => props.detail.tools)
const toolsUnavailable = computed(() => props.detail.unavailable_sections.includes("tools"))
const failedCount = computed(() => tools.value.filter((tool) => tool.error_code !== null || tool.status !== "ok").length)

function toolDuration(tool: PublicOperatorTraceDetail["tools"][number]): string {
  if (tool.started_at === null || tool.ended_at === null) return "Not recorded"
  const started = Date.parse(tool.started_at)
  const ended = Date.parse(tool.ended_at)
  if (!Number.isFinite(started) || !Number.isFinite(ended) || ended < started) return "Not recorded"
  return formatDuration(ended - started)
}

const toolColumns: IxTableColumn<never>[] = [
  { key: "tool", header: "Tool", value: (row) => (row as ToolRow).tool_name },
  { key: "status", header: "Status", value: (row) => (row as ToolRow).status },
  { key: "error", header: "Error", value: (row) => (row as ToolRow).error_code ?? "None reported" },
  { key: "started", header: "Started", value: (row) => formatGovernStampMillis((row as ToolRow).started_at) },
  { key: "ended", header: "Ended", value: (row) => formatGovernStampMillis((row as ToolRow).ended_at) },
  { key: "duration", header: "Duration", align: "right", value: (row) => toolDuration(row as ToolRow) },
]

function toolKey(row: never, index: number): string {
  return `${(row as ToolRow).tool_name}-${index}`
}
</script>

<template>
  <section class="min-w-0" aria-label="Tool calls">
    <GovernPendingData
      v-if="toolsUnavailable"
      title="Tool calls"
      :contract="EXPLORE_TRACE_DETAIL_CONTRACT"
      description="The contract marked tools unavailable for this run. Which calls it made is unknown, not zero."
    />

    <GovernEmptyState
      v-else-if="tools.length === 0"
      title="No tool calls recorded"
    />

    <div v-else class="min-w-0">
      <p class="mb-1.5 flex flex-wrap items-baseline justify-between gap-2">
        <span class="text-xs font-medium text-fg-1">Tool calls</span>
        <span class="font-mono text-[0.6875rem] leading-4 text-fg-3">
          {{ formatGovernNumber(tools.length) }} recorded
          <span v-if="failedCount"> · {{ formatGovernNumber(failedCount) }} reported an error</span>
        </span>
      </p>
      <div class="min-w-0 overflow-hidden rounded-lg border border-line-subtle">
        <IxDataTable
          :columns="toolColumns"
          :rows="tools"
          label="Tool calls table"
          :row-key="toolKey"
        >
          <template #cell-tool="{ row }">
            <span class="truncate font-mono text-xs text-fg-1" :title="(row as ToolRow).tool_name">{{ (row as ToolRow).tool_name }}</span>
          </template>
          <template #cell-status="{ row }">
            <span class="font-mono text-xs" :class="(row as ToolRow).status === 'ok' ? 'text-fg-2' : 'text-crit'">{{ (row as ToolRow).status }}</span>
          </template>
          <template #cell-error="{ row }">
            <span
              class="truncate font-mono text-xs"
              :class="(row as ToolRow).error_code ? 'text-crit' : 'text-fg-3'"
              :title="(row as ToolRow).error_code ?? ''"
            >
              {{ (row as ToolRow).error_code ?? "None reported" }}
            </span>
          </template>
          <template #cell-started="{ row }">
            <span
              class="font-mono text-xs text-fg-2"
              :title="formatGovernStampMillis((row as ToolRow).started_at)"
            >
              {{ formatGovernStampMillis((row as ToolRow).started_at) }}
            </span>
          </template>
          <template #cell-ended="{ row }">
            <span
              class="font-mono text-xs text-fg-2"
              :title="formatGovernStampMillis((row as ToolRow).ended_at)"
            >
              {{ formatGovernStampMillis((row as ToolRow).ended_at) }}
            </span>
          </template>
          <template #cell-duration="{ row }">
            <span class="whitespace-nowrap font-mono text-xs text-fg-2 tabular-nums">{{ toolDuration(row as ToolRow) }}</span>
          </template>
        </IxDataTable>
      </div>
    </div>
  </section>
</template>
