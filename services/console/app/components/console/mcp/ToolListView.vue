<script setup lang="ts">
import { computed } from "vue"
import { Filter, Flag } from "@lucide/vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import McpToolDrawer from "./McpToolDrawer.vue"
import McpToolsTable from "./McpToolsTable.vue"
import { toolByName, useMcpToolsSurface, MCP_TOOLS_CONTRACT } from "@/lib/mcp-content"
import { filterTools } from "@/lib/mcp-detail"
import type { ToolListState } from "@/lib/tool-preview"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The MCP tools page (board 46).
 *
 * The board draws one Tools table, a query bar and the illustrative-fixtures row.
 * The row readout stays a drawer; it carries the tool's proposed contract and no
 * invoke control.
 */
const props = defineProps<{ state: ToolListState; previewState: PreviewState }>()
const emit = defineEmits<{ update: [state: ToolListState] }>()

const surfaceData = useMcpToolsSurface()

const rows = computed(() =>
  surfaceData.data
    ? filterTools(surfaceData.data.tools, { q: props.state.search, effects: props.state.effects })
    : [],
)

const effectiveState = computed<PreviewState>(() =>
  props.previewState === "fixture" && rows.value.length === 0 && (props.state.search || props.state.effects.length)
    ? "empty"
    : props.previewState,
)

const selected = computed(() =>
  surfaceData.data && props.state.tool ? toolByName(surfaceData.data, props.state.tool) : null,
)
const drawerOpen = computed(() => Boolean(selected.value))

const filterFields = computed(() =>
  (surfaceData.data?.tools ?? []).map((tool) => ({
    group: tool.server,
    field: `tool:${tool.name}`,
    label: tool.name,
  })),
)

function update(patch: Partial<ToolListState>): void {
  emit("update", { ...props.state, ...patch })
}

function onSearch(text: string): void {
  update({ search: text.slice(0, 120) })
}

function onFilterField(field: string): void {
  const [, value] = field.split(":")
  if (value) update({ search: value })
}

function onOpen(name: string): void {
  update({ tool: name })
}

function onDrawerOpen(open: boolean): void {
  if (!open) update({ tool: "" })
}

const unavailable = computed(() => surfaceData.status === "unavailable")
function retry(): void {
  void surfaceData.refresh()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <header class="flex flex-col gap-1">
      <h1 class="ix-page-title text-fg-1" tabindex="-1" data-page-title>MCP tools</h1>
      <p class="text-sm text-fg-3">Which operator tools exist, and who may call them?</p>
    </header>

    <IxQueryBar
      :tokens="[]"
      :text="state.search"
      label="Filter tools"
      placeholder="Filter by tool or server…"
      @submit="onSearch"
    >
      <template #actions>
        <IxFilterPopover :fields="filterFields" label="Filter by tool" @select="onFilterField">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>

        <button
          type="button"
          disabled
          aria-disabled="true"
          title="Read-only"
          class="inline-flex h-6 cursor-not-allowed items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-xs text-fg-3 opacity-60"
        >
          <Flag :size="13" :stroke-width="1.75" aria-hidden="true" />
          Save view
        </button>
      </template>
    </IxQueryBar>

    <IxVerdict
      v-if="unavailable"
      tone="unavailable"
      eyebrow="contract failed"
      title="Could not read mcp tools"
      body="Showing nothing rather than old data. Your filters are kept."
      meta="operator.mcp.tools.v1"
    >
      <template #actions><button type="button" class="ix-button-secondary" @click="retry">Retry</button></template>
    </IxVerdict>

    <PreviewStatePanel
      v-else
      :state="effectiveState"
      surface="MCP tools"
      :contract="MCP_TOOLS_CONTRACT"
      empty-title="0 tools match"
      empty-body="Clear the search."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading the tool catalogue</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 5" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <template v-if="surfaceData.data">
        <McpToolsTable
          :rows="rows"
          :total="surfaceData.data.catalogueTotal"
          :selected-tool="state.tool"
          @open="onOpen"
        />

        <IxNotExposed
          label="Illustrative fixtures"
          reason="no operator route is served for this surface yet"
          source="design only"
        />
      </template>
    </PreviewStatePanel>

    <McpToolDrawer :open="drawerOpen" :tool="selected" @update:open="onDrawerOpen" />
  </div>
</template>
