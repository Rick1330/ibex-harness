<script setup lang="ts">
import { computed } from "vue"
import { X } from "@lucide/vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import type { DirectiveFacet } from "@/lib/directive-view"

/**
 * The Filters panel (board 31's `Filters` chip opens it, 270px).
 *
 * Four facets come from `IxFacetPanel`: state, agent, injection mode and whether
 * the pointer names a version, each with a count computed against the current
 * result so a click never returns zero. Below them sit the controls that change
 * the *read* rather than the page — the agent scope the API accepts — and the
 * honesty note the design asks for: every other control filters the page that
 * was loaded, because the contract has no server-side equivalent.
 */
const props = defineProps<{
  facets: DirectiveFacet[]
  /** The request-scoped agent filter, when one is set. */
  agentId: string | null
  /** Rows loaded by the read, for the "Filtered locally" note. */
  loaded: number
  /** Why a saved view matches nothing, when it needs a field the contract lacks. */
  viewNote: string | null
}>()

const emit = defineEmits<{
  toggle: [field: string, value: string, selected: boolean]
  clear: []
  clearAgent: []
}>()

const localNote = computed(() => `Filtered locally · ${props.loaded.toLocaleString("en-GB")} loaded`)

function onToggle(field: string, value: string, selected: boolean): void {
  emit("toggle", field, value, selected)
}
</script>

<template>
  <IxFacetPanel
    id="directive-filters"
    :facets="facets"
    :local-count="loaded"
    :local-note="localNote"
    @toggle="onToggle"
    @clear="emit('clear')"
  >
    <div class="mt-4 flex flex-col gap-2 border-t border-line-subtle pt-3">
      <p class="text-[0.75rem] font-medium text-fg-3">Scope</p>

      <div v-if="agentId" class="flex flex-col gap-1">
        <span class="text-[0.6875rem] leading-4 text-fg-3">The read is limited to this agent id.</span>
        <div class="flex items-center gap-1.5">
          <code class="min-w-0 truncate rounded border border-line bg-raised px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-2" :title="agentId">
            {{ agentId }}
          </code>
          <button
            type="button"
            class="inline-flex size-5 shrink-0 items-center justify-center rounded text-fg-3 transition-colors hover:bg-raised hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
            aria-label="Clear the agent scope"
            @click="emit('clearAgent')"
          >
            <X :size="11" :stroke-width="2.2" aria-hidden="true" />
          </button>
        </div>
      </div>
      <p v-else class="text-[0.6875rem] leading-4 text-fg-3">
        No agent scope is set. The read covers this organization's first cursor page.
      </p>

      <p v-if="viewNote" class="rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3" role="note">
        {{ viewNote }}
      </p>

      <p class="text-[0.6875rem] leading-4 text-fg-3">
        State and agent scope change what is read; every other control filters the rows already loaded. The list contract
        has no server-side equivalent for them.
      </p>
      <IxSourceLabel source="operator.directives.read.v1" />
    </div>
  </IxFacetPanel>
</template>
