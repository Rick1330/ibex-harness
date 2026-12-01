<script setup lang="ts">
import { computed, ref } from "vue"
import { X } from "@lucide/vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import SessionEvidenceFacet from "@/components/console/session/list/SessionEvidenceFacet.vue"
import SessionLatencyFacet from "@/components/console/session/list/SessionLatencyFacet.vue"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import {
  AGENT_ID_FILTER_INVALID,
  SESSION_STATUS_LABELS,
  parseAgentIdFilter,
  type SessionFilterOption,
} from "@/lib/session-list"
import type { SessionFacet, SessionLatencyBucket, SessionMemoryActivity } from "@/lib/session-view"
import type { SessionStatus } from "~~/shared/operator/contracts"

/**
 * The Filters panel (board 14, 270px).
 *
 * Four facets come from `IxFacetPanel`: Status, Agent, Memory activity and Tool
 * called, each with a count computed against the current result so a click never
 * returns zero. Two things the frozen primitive cannot express are rendered in
 * its slot, in the board's order:
 *
 * - **Evidence** — not in the list contract, so it is a dashed not-exposed row
 *   rather than four invented zeroes;
 * - **Latency** — the board's range bar plus the three buckets that exist, with
 *   real counts.
 *
 * Below them sit the *request-scoped* controls: the agent selector and the agent
 * UUID entry filter the read itself, and the linked-status notice says when a URL
 * is limiting the read. The last line is the honesty note the design asks for:
 * every other control filters the page that was loaded.
 */
const props = defineProps<{
  scope: { status: SessionStatus | null; agentId: string | null }
  options: { agents: SessionFilterOption[] }
  facets: SessionFacet[]
  latency: {
    values: { value: SessionLatencyBucket; label: string; count: number; selected: boolean }[]
    rangeLabel: string
  }
  /** Rows loaded by the read, for the "Filtered locally" note. */
  loaded: number
  /** Why a saved view matches nothing, when it needs a field the contract lacks. */
  viewNote: string | null
  facetSelectionCount: number
}>()

const emit = defineEmits<{
  toggle: [field: string, value: string, selected: boolean]
  "toggle-memory": [value: SessionMemoryActivity]
  "toggle-latency": [bucket: SessionLatencyBucket]
  clear: []
  agent: [value: string | null]
  "clear-status": []
}>()

const agentIdInput = ref("")
const agentIdError = ref<string | null>(null)

const linkedStatus = computed(() => (props.scope.status === null ? "" : SESSION_STATUS_LABELS[props.scope.status]))

const agentIdHelpId = computed(() =>
  agentIdError.value === null ? "session-agent-id-help" : "session-agent-id-help session-agent-id-error",
)

function readSelect(event: Event): string | null {
  const value = (event.target as HTMLSelectElement).value
  return value === "" ? null : value
}

/**
 * The select can only list the agents one page returned. This entry path names
 * any agent by id, but only a complete UUID: the API field is a UUID, so a
 * partial id would be a request it answers with a validation error.
 */
function applyAgentId(): void {
  const parsed = parseAgentIdFilter(agentIdInput.value)
  if (parsed === null) {
    agentIdError.value = AGENT_ID_FILTER_INVALID
    return
  }
  agentIdError.value = null
  agentIdInput.value = ""
  emit("agent", parsed)
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  if (field === "memory") {
    emit("toggle-memory", value as SessionMemoryActivity)
    return
  }
  emit("toggle", field, value, selected)
}
</script>

<template>
  <aside :id="FILTER_PANEL_IDS.sessions" class="min-w-0" aria-label="Session filters">
    <IxFacetPanel
      :facets="facets"
      :local-count="loaded"
      @toggle="onFacetToggle"
      @clear="emit('clear')"
    >
      <div class="flex flex-col gap-4 border-t border-line-subtle pt-3">
        <SessionEvidenceFacet />
        <SessionLatencyFacet
          :range-label="latency.rangeLabel"
          :values="latency.values"
          @toggle="emit('toggle-latency', $event)"
        />

        <section class="flex flex-col gap-2" aria-labelledby="session-request-facets">
          <div class="flex items-center justify-between gap-2">
            <h3 id="session-request-facets" class="text-xs font-medium text-fg-3">Narrows the read</h3>
            <button
              v-if="facetSelectionCount + (scope.status ? 1 : 0) + (scope.agentId ? 1 : 0) > 0"
              type="button"
              class="text-[0.6875rem] text-fg-3 underline underline-offset-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              @click="emit('clear')"
            >
              Clear
            </button>
          </div>

          <label class="flex min-w-0 flex-col gap-1">
            <span class="ix-label">Agent</span>
            <select class="ix-input h-8 text-xs" :value="scope.agentId ?? ''" @change="emit('agent', readSelect($event))">
              <option value="">Any agent</option>
              <option v-for="option in options.agents" :key="option.value" :value="option.value">
                {{ option.label }}
              </option>
            </select>
          </label>

          <form class="flex min-w-0 flex-col gap-1" novalidate @submit.prevent="applyAgentId">
            <label class="flex min-w-0 flex-col gap-1">
              <span class="ix-label">Agent ID</span>
              <input
                v-model="agentIdInput"
                type="text"
                class="ix-input h-8 font-mono text-[0.6875rem]"
                placeholder="00000000-0000-4000-8000-000000000000"
                autocomplete="off"
                spellcheck="false"
                :aria-invalid="agentIdError !== null"
                :aria-describedby="agentIdHelpId"
                @input="agentIdError = null"
              >
            </label>
            <p id="session-agent-id-help" class="text-[0.625rem] leading-4 text-fg-3">
              One agents page is listed; paste a full UUID for any other agent.
            </p>
            <p v-if="agentIdError" id="session-agent-id-error" class="text-[0.625rem] leading-4 text-warn" role="alert">
              {{ agentIdError }}
            </p>
            <button type="submit" class="ix-button-secondary h-8 self-start px-2.5 text-xs">Filter by ID</button>
          </form>

          <div
            v-if="scope.status"
            class="flex items-start justify-between gap-2 rounded-md border border-line-subtle bg-raised px-2 py-1.5"
          >
            <span class="text-[0.6875rem] leading-4 text-fg-2">
              This link limits the read to <span class="font-medium text-fg-1">{{ linkedStatus }}</span> sessions only.
            </span>
            <button
              type="button"
              class="mt-0.5 inline-flex size-4 shrink-0 items-center justify-center rounded text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
              aria-label="Remove the linked outcome filter"
              @click="emit('clear-status')"
            >
              <X :size="11" :stroke-width="2" aria-hidden="true" />
            </button>
          </div>

          <p v-if="viewNote" class="rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3">
            {{ viewNote }}
          </p>
        </section>
      </div>
    </IxFacetPanel>
  </aside>
</template>
