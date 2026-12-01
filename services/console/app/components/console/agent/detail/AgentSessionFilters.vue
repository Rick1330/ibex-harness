<script setup lang="ts">
import { computed } from "vue"
import { X } from "@lucide/vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import SessionLatencyFacet from "@/components/console/session/list/SessionLatencyFacet.vue"
import AgentNotExposedNote from "./AgentNotExposedNote.vue"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import { SESSION_STATUS_LABELS } from "@/lib/session-list"
import type { SessionFacet, SessionLatencyBucket, SessionMemoryActivity } from "@/lib/session-view"
import type { SessionStatus } from "~~/shared/operator/contracts"

/**
 * The Filters panel for one agent's sessions (board 27, 270px).
 *
 * The organization index's panel is not reusable here: its Agent select and Agent
 * UUID entry path would let a reader step outside the route's fixed scope. What
 * *is* shared is everything that reads the same facets — `IxFacetPanel`, the
 * latency bar and the status notice. The two fields the board shows that no
 * contract carries (directive **version**, end user) render the dashed
 * not-exposed marker instead of an invented list.
 */
const props = defineProps<{
  facets: SessionFacet[]
  latency: {
    values: { value: SessionLatencyBucket; label: string; count: number; selected: boolean }[]
    rangeLabel: string
  }
  /** Rows loaded by the read, for the "Filtered locally" note. */
  loaded: number
  status: SessionStatus | null
  facetSelectionCount: number
}>()

const emit = defineEmits<{
  toggle: [field: string, value: string, selected: boolean]
  "toggle-memory": [value: SessionMemoryActivity]
  "toggle-latency": [bucket: SessionLatencyBucket]
  clear: []
  "clear-status": []
}>()

const scopedFacets = computed(() => props.facets.filter((facet) => facet.field !== "agent"))
const linkedStatus = computed(() => (props.status === null ? "" : SESSION_STATUS_LABELS[props.status]))

function onFacetToggle(field: string, value: string, selected: boolean): void {
  if (field === "memory") {
    emit("toggle-memory", value as SessionMemoryActivity)
    return
  }
  emit("toggle", field, value, selected)
}
</script>

<template>
  <aside :id="FILTER_PANEL_IDS.agentSessions" class="min-w-0" aria-label="Session filters">
    <IxFacetPanel :facets="scopedFacets" :local-count="loaded" @toggle="onFacetToggle" @clear="emit('clear')">
      <div class="flex flex-col gap-4 border-t border-line-subtle pt-3">
        <SessionLatencyFacet
          :range-label="latency.rangeLabel"
          :values="latency.values"
          @toggle="emit('toggle-latency', $event)"
        />

        <AgentNotExposedNote
          label="Directive version"
          reason="not in this read"
          source="operator.directives.read.v1"
        />
        <AgentNotExposedNote
          label="End user"
          reason="user ids are not in the session contract"
          source="operator.sessions.read.v1"
        />

        <span
          v-if="status"
          class="inline-flex h-5 w-fit items-center gap-1 rounded border border-line bg-raised px-1.5 font-mono text-[0.6875rem] leading-none text-fg-2"
        >
          status:{{ linkedStatus }}
          <button
            type="button"
            class="inline-flex size-3.5 shrink-0 items-center justify-center rounded text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
            aria-label="Remove the linked outcome filter"
            @click="emit('clear-status')"
          >
            <X :size="10" :stroke-width="2" aria-hidden="true" />
          </button>
        </span>
      </div>
    </IxFacetPanel>
  </aside>
</template>
