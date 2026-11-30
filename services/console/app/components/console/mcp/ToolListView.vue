<script setup lang="ts">
import { computed } from "vue"
import { Filter } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxFilterPopover from "@/components/ix/IxFilterPopover.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxQueryBar from "@/components/ix/IxQueryBar.vue"
import PreviewStatePanel from "@/components/console/preview/PreviewStatePanel.vue"
import McpToolDrawer from "./McpToolDrawer.vue"
import McpToolsTable from "./McpToolsTable.vue"
import { toolByName, useMcpToolsSurface, MCP_TOOLS_CONTRACT, type ToolEffect } from "@/lib/mcp-content"
import { filterTools } from "@/lib/mcp-detail"
import type { ToolListState } from "@/lib/tool-preview"
import type { PreviewState } from "@/lib/preview-state"

/**
 * The MCP tools page (board 46).
 *
 * The tool inventory is design-only, so the seam returns the labelled fixture and
 * `readLive` throws. `q` and the side-effect filter narrow the table; `tool` selects
 * a row for the read-only contract drawer. All three are the existing tool query
 * contract, unchanged.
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

const effectOptions: { value: ToolEffect | "all"; label: string }[] = [
  { value: "all", label: "any effect" },
  { value: "read-only", label: "read-only" },
  { value: "mutating", label: "mutating" },
]

const filterFields = computed(() =>
  (surfaceData.data?.tools ?? []).map((tool) => ({
    group: tool.server,
    field: `tool:${tool.name}`,
    label: tool.name,
  })),
)

const notes = [
  {
    lead: "Nothing here is served.",
    body: "operator.mcp.tools.v1 is the intended contract. No operator route serves it, so the catalogue, its schemas and every count are labelled fixtures.",
  },
  {
    lead: "A tool is an API.",
    body: "The drawer carries the schema, approval rule, idempotency and bounds a caller needs. They are a proposed contract, marked as such, because the board has no column for them.",
  },
  {
    lead: "Nothing is invoked.",
    body: "The console has no invoke control. Calling a tool is a write action against a live system; this page reads what exists and who may call it.",
  },
  {
    lead: "Counts are 24 hours.",
    body: "Calls and errors cover the last 24 hours, as the column headers say. A zero is a fixture zero, not an absence of data.",
  },
]

function update(patch: Partial<ToolListState>): void {
  emit("update", { ...props.state, ...patch })
}

function onSearch(text: string): void {
  update({ search: text.slice(0, 120) })
}

function onEffect(value: string): void {
  update({ effects: value === "all" ? [] : [value as ToolEffect] })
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
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <ConsolePageHeader
      title="MCP tools"
      state="illustrative"
      :verdict="
        surfaceData.data
          ? `Preview renders ${surfaceData.data.tools.length} of ${surfaceData.data.catalogueTotal} catalogue tools. The tool inventory is not served, so no schema, count, or permission is claimed.`
          : 'Preview renders the tool catalogue. The inventory is not served, so no permission is claimed.'
      "
      :contract="`${MCP_TOOLS_CONTRACT} · design only`"
      scope="Organization · operator tool catalogue"
      range="Calls and errors over 24 h"
      :observed="surfaceData.data?.observedAt"
      coverage="0% live · illustrative only"
      :notes="notes"
    >
      <div class="text-sm text-fg-3">Which operator tools exist, and who may call them?</div>
    </ConsolePageHeader>

    <IxQueryBar
      :tokens="[]"
      :text="state.search"
      label="Filter tools"
      placeholder="Filter by tool or server…"
      @submit="onSearch"
    >
      <template #actions>
        <label class="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2 text-xs text-fg-2">
          <span class="text-fg-3">Effect</span>
          <select
            class="cursor-pointer border-0 bg-transparent pr-1 text-xs text-fg-1 outline-none"
            aria-label="Side effect"
            :value="state.effects.length === 1 ? state.effects[0] : 'all'"
            @change="onEffect(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="option in effectOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>

        <IxFilterPopover :fields="filterFields" label="Filter by tool" @select="onFilterField">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-6 items-center gap-1.5 rounded border border-line bg-raised px-2 text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              title="Build a filter (F)"
            >
              <Filter :size="13" :stroke-width="1.75" aria-hidden="true" />
              Filters
            </button>
          </template>
        </IxFilterPopover>
      </template>
    </IxQueryBar>

    <PreviewStatePanel
      :state="effectiveState"
      surface="MCP tools"
      :contract="MCP_TOOLS_CONTRACT"
      empty-title="No tool matches this view"
      empty-body="Clear the search or set the effect filter back to any effect."
    >
      <template #skeleton>
        <div class="ix-panel" aria-busy="true" aria-live="polite">
          <p class="sr-only">Reading the tool catalogue</p>
          <div class="flex flex-col gap-3 p-4">
            <span v-for="index in 5" :key="index" class="h-8 animate-pulse rounded bg-raised" />
          </div>
        </div>
      </template>

      <div v-if="surfaceData.data" class="flex min-w-0 flex-col gap-4">
        <McpToolsTable
          :rows="rows"
          :total="surfaceData.data.catalogueTotal"
          :selected-tool="state.tool"
          @open="onOpen"
        />

        <div class="flex flex-wrap items-center justify-between gap-2">
          <IxNotExposed
            label="Illustrative fixtures"
            reason="no operator route is served for this surface yet"
            source="design only"
          />
          <span class="font-mono text-[0.6875rem] text-fg-3">observed {{ surfaceData.data.observedAt }}</span>
        </div>
      </div>
    </PreviewStatePanel>

    <McpToolDrawer :open="drawerOpen" :tool="selected" @update:open="onDrawerOpen" />
  </div>
</template>
