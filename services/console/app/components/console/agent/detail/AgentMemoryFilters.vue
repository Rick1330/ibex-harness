<script setup lang="ts">
import { computed } from "vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import MemoryConfidenceFacet from "@/components/console/memory/list/MemoryConfidenceFacet.vue"
import MemoryFlagsFacet from "@/components/console/memory/list/MemoryFlagsFacet.vue"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import type { MemoryConfidenceBucket, MemoryFlag } from "@/lib/memory-list"
import type { MemoryFacet, MemoryFacetValue } from "@/lib/memory-view"

/**
 * The Filters panel for one agent's memories (board 28).
 *
 * The organization panel's Agent select and agent/session UUID entry paths would
 * let a reader step outside the route's fixed scope, so this panel keeps only the
 * facets that filter the loaded page: category, status, source, tag, the three
 * live flags and the confidence buckets. Counts are computed against the current
 * result, so a click never returns zero.
 */
const props = defineProps<{
  facets: MemoryFacet[]
  flags: { values: MemoryFacetValue[] }
  confidence: {
    values: { value: MemoryConfidenceBucket; label: string; count: number; selected: boolean }[]
    rangeLabel: string
  }
  loaded: number
}>()

const emit = defineEmits<{
  toggle: [field: string, value: string, selected: boolean]
  "toggle-flag": [flag: MemoryFlag]
  "toggle-confidence": [bucket: MemoryConfidenceBucket]
  clear: []
}>()

const scopedFacets = computed(() => props.facets.filter((facet) => facet.field !== "agent"))

function onToggle(field: string, value: string, selected: boolean): void {
  emit("toggle", field, value, selected)
}
</script>

<template>
  <aside :id="FILTER_PANEL_IDS.agentMemories" class="min-w-0" aria-label="Memory filters">
    <IxFacetPanel :facets="scopedFacets" :local-count="loaded" @toggle="onToggle" @clear="emit('clear')">
      <div class="flex flex-col gap-4 border-t border-line-subtle pt-3">
        <MemoryFlagsFacet :values="flags.values" @toggle="emit('toggle-flag', $event)" />
        <MemoryConfidenceFacet
          :range-label="confidence.rangeLabel"
          :values="confidence.values"
          @toggle="emit('toggle-confidence', $event)"
        />
        <p class="text-[0.6875rem] leading-4 text-fg-3">
          The agent is fixed by the route. Every control here filters the page that was loaded.
        </p>
      </div>
    </IxFacetPanel>
  </aside>
</template>
