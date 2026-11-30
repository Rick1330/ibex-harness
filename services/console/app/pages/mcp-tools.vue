<script setup lang="ts">
import { ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import ToolListView from "@/components/console/mcp/ToolListView.vue"
import { MCP_TOOLS_FIXTURE, toolByName } from "@/lib/mcp-content"
import {
  parseToolQuery,
  serializeToolQuery,
  type ToolListState,
} from "@/lib/tool-preview"
import { parsePreviewState } from "@/lib/preview-state"

const route = useRoute()
const router = useRouter()

/**
 * `?tool=` names a row of the catalogue this page renders.
 *
 * The shared tool codec validates `tool` against the older `tool-preview`
 * catalogue, which holds a different set of tools. Rather than growing that list
 * a second time, the page validates the raw parameter against the catalogue in
 * `mcp-content` — the same rule, applied to the list actually on screen — and
 * leaves the codec's parameter name and shape untouched. A name neither list
 * knows still resolves to no selection.
 */
function initialState(query: Record<string, unknown>): ToolListState {
  const parsed = parseToolQuery(query)
  const raw = query.tool
  const requested = typeof raw === "string" ? raw : ""
  return {
    ...parsed,
    tool: requested && toolByName(MCP_TOOLS_FIXTURE, requested) ? requested : "",
  }
}

const state = ref<ToolListState>(initialState(route.query))

useHead({ title: "MCP tools · IBEX Console" })

function serialized(value: ToolListState): string {
  return serializeToolQuery(value).toString()
}

watch(
  state,
  (next) => {
    if (!import.meta.client) return
    if (serialized(next) === serialized(initialState(route.query))) return
    void router.replace({ query: Object.fromEntries(serializeToolQuery(next)) }).catch(() => undefined)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (route.path !== "/mcp-tools") return
    const parsed = initialState(route.query)
    if (serialized(parsed) !== serialized(state.value)) state.value = parsed
  },
)
</script>

<template>
  <ToolListView
    :state="state"
    :preview-state="parsePreviewState(route.query.state)"
    @update="state = $event"
  />
</template>
