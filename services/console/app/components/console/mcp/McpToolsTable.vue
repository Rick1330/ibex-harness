<script setup lang="ts">
import { computed } from "vue"
import IxDataTable from "@/components/ix/IxDataTable.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxPreviewChip from "@/components/ix/IxPreviewChip.vue"
import type { McpTool } from "@/lib/mcp-content"
import { toolRowViews, type ToolRowView } from "@/lib/mcp-detail"

/**
 * "Tools" (board 46): the board's five columns over the modelled catalogue. The
 * tool name opens the contract drawer; the row carries no badge the board does
 * not draw.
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
  { key: "server", header: "Server", mono: true, width: "10.625rem" },
  { key: "calls", header: "Calls, 24 h", align: "right" as const, mono: true, width: "8.125rem" },
  { key: "callers", header: "Who may call", align: "right" as const, mono: true, width: "7.5rem" },
  { key: "errors", header: "Errors", align: "right" as const, mono: true, width: "6.25rem" },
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
          <button
            type="button"
            class="w-fit truncate text-left font-mono text-[0.78125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            :aria-label="`Open the contract for ${(row as ToolRowView).name}`"
            :aria-expanded="selectedTool === (row as ToolRowView).name"
            @click="emit('open', (row as ToolRowView).name)"
          >{{ (row as ToolRowView).name }}</button>
          <span class="truncate text-[0.78125rem] leading-4 text-fg-3">{{ (row as ToolRowView).description }}</span>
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
        <span class="font-mono text-xs tabular-nums">{{ (row as ToolRowView).errorLabel }}</span>
      </template>
    </IxDataTable>
  </IxPanel>
</template>
