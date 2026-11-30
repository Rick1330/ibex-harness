<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import type { McpTool } from "@/lib/mcp-content"
import { toolRowViews, toolErrorTone, type ToolRowView } from "@/lib/mcp-detail"

/**
 * "Tools" (board 46).
 *
 * The board's five columns over the modelled catalogue. The tool name is a button
 * that opens the contract drawer; the side effect rides beside the name as a badge
 * so a mutating tool is never mistaken for a read.
 */
const props = defineProps<{
  rows: McpTool[]
  total: number
  selectedTool: string
}>()

const emit = defineEmits<{ open: [name: string] }>()

const views = computed(() => toolRowViews(props.rows))

const columns = [
  { key: "tool", header: "Tool" },
  { key: "server", header: "Server", mono: true, width: "10rem" },
  { key: "calls", header: "Calls, 24 h", align: "right" as const, mono: true, width: "9rem" },
  { key: "callers", header: "Who may call", align: "right" as const, mono: true, width: "9rem" },
  { key: "errors", header: "Errors", align: "right" as const, mono: true, width: "8rem" },
]

const rowKey = (row: never): string => (row as ToolRowView).name
</script>

<template>
  <IxPanel title="Tools" :sub="`${rows.length} of ${total}`" flush>
    <template #actions>
      <IxPreviewChip />
    </template>

    <IxDataTable
      :columns="columns"
      :rows="views"
      label="Operator tool catalogue, from the labelled preview fixture"
      :row-key="rowKey"
      density="tall"
      empty-label="No tool matches this filter."
    >
      <template #cell-tool="{ row }">
        <span class="flex min-w-0 flex-col gap-0.5 text-left">
          <span class="flex min-w-0 items-center gap-2">
            <button
              type="button"
              class="truncate font-mono text-xs font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              :aria-label="`Open the contract for ${(row as ToolRowView).name}`"
              :aria-expanded="selectedTool === (row as ToolRowView).name"
              @click="emit('open', (row as ToolRowView).name)"
            >{{ (row as ToolRowView).name }}</button>
            <IxBadge :tone="(row as ToolRowView).effectTone">{{ (row as ToolRowView).effectLabel }}</IxBadge>
          </span>
          <span class="truncate text-[0.6875rem] leading-4 text-fg-3">{{ (row as ToolRowView).description }}</span>
        </span>
      </template>
      <template #cell-server="{ row }">
        <span class="font-mono text-xs">{{ (row as ToolRowView).server }}</span>
      </template>
      <template #cell-calls="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as ToolRowView).callsLabel }}</span>
      </template>
      <template #cell-callers="{ row }">
        <span class="font-mono text-xs tabular-nums">{{ (row as ToolRowView).callersLabel }}</span>
      </template>
      <template #cell-errors="{ row }">
        <IxBadge :tone="toolErrorTone(Number.parseFloat((row as ToolRowView).errorLabel))">
          {{ (row as ToolRowView).errorLabel }}
        </IxBadge>
      </template>
    </IxDataTable>

    <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle px-3 py-2">
      <IxSourceLabel source="operator.mcp.tools.v1 · design only" />
      <span class="text-[0.6875rem] leading-4 text-fg-3">
        Reads and writes are named on the row. The console cannot invoke a tool.
      </span>
    </div>
  </IxPanel>
</template>
