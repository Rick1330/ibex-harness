<script setup lang="ts">
import { computed, ref } from "vue"
import { X } from "@lucide/vue"
import IxFacetPanel from "@/components/ix/IxFacetPanel.vue"
import MemoryConfidenceFacet from "@/components/console/memory/list/MemoryConfidenceFacet.vue"
import MemoryFlagsFacet from "@/components/console/memory/list/MemoryFlagsFacet.vue"
import { FILTER_PANEL_IDS } from "@/lib/filter-panels"
import { MEMORY_CATEGORY_LABELS, MEMORY_ID_FILTER_INVALID, MEMORY_STATUS_LABELS, parseMemoryIdFilter } from "@/lib/memory-list"
import type { MemoryConfidenceBucket, MemoryFilterOption, MemoryFlag } from "@/lib/memory-list"
import type { MemoryFacet, MemoryFacetValue } from "@/lib/memory-view"
import type { MemoryCategory, MemoryStatus } from "~~/shared/operator/contracts"

/**
 * The Filters panel (board 20, 270px).
 *
 * Five facets come from `IxFacetPanel`: Category, Status, Agent, Source and Tag,
 * each with a count computed against the current result so a click never returns
 * zero. Two things the frozen primitive cannot express are rendered in its slot,
 * in the board's order: **Flags** (all live booleans) and **Confidence** (the
 * board's range bar plus three operable buckets).
 *
 * Below them sit the *request-scoped* controls the read accepts: the agent
 * selector and the agent and session UUID entry paths. A linked `status` or
 * `category` URL is shown as a removable token, so the panel looks like the
 * board's filter tokens rather than a paragraph.
 */
const props = defineProps<{
  scope: {
    status: MemoryStatus | null
    category: MemoryCategory | null
    agentId: string | null
    sessionId: string | null
  }
  options: { agents: MemoryFilterOption[] }
  facets: MemoryFacet[]
  flags: { values: MemoryFacetValue[] }
  confidence: {
    values: { value: MemoryConfidenceBucket; label: string; count: number; selected: boolean }[]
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
  "toggle-flag": [flag: MemoryFlag]
  "toggle-confidence": [bucket: MemoryConfidenceBucket]
  clear: []
  agent: [value: string | null]
  session: [value: string | null]
  "clear-status": []
  "clear-category": []
}>()

const agentIdInput = ref("")
const sessionIdInput = ref("")
const agentError = ref<string | null>(null)
const sessionError = ref<string | null>(null)

const linkedStatus = computed(() => (props.scope.status === null ? "" : MEMORY_STATUS_LABELS[props.scope.status]))
const linkedCategory = computed(() =>
  props.scope.category === null ? "" : MEMORY_CATEGORY_LABELS[props.scope.category],
)

function readSelect(event: Event): string | null {
  const value = (event.target as HTMLSelectElement).value
  return value === "" ? null : value
}

/**
 * The selects and the entry paths can name an agent or session outside the loaded
 * page. Only a complete UUID is accepted: the API fields are UUIDs, so a partial
 * id would be a request it answers with a validation error.
 */
function applyAgentId(): void {
  const parsed = parseMemoryIdFilter(agentIdInput.value)
  if (parsed === null) {
    agentError.value = MEMORY_ID_FILTER_INVALID
    return
  }
  agentError.value = null
  agentIdInput.value = ""
  emit("agent", parsed)
}

function applySessionId(): void {
  const parsed = parseMemoryIdFilter(sessionIdInput.value)
  if (parsed === null) {
    sessionError.value = MEMORY_ID_FILTER_INVALID
    return
  }
  sessionError.value = null
  sessionIdInput.value = ""
  emit("session", parsed)
}

function onFacetToggle(field: string, value: string, selected: boolean): void {
  emit("toggle", field, value, selected)
}
</script>

<template>
  <aside :id="FILTER_PANEL_IDS.memories" class="min-w-0" aria-label="Memory filters">
    <IxFacetPanel :facets="facets" :local-count="loaded" @toggle="onFacetToggle" @clear="emit('clear')">
      <div class="flex flex-col gap-4 border-t border-line-subtle pt-3">
        <MemoryFlagsFacet :values="flags.values" @toggle="emit('toggle-flag', $event)" />
        <MemoryConfidenceFacet
          :range-label="confidence.rangeLabel"
          :values="confidence.values"
          @toggle="emit('toggle-confidence', $event)"
        />

        <section class="flex flex-col gap-2 border-t border-line-subtle pt-3">
          <div v-if="scope.status || scope.category" class="flex flex-wrap items-center gap-1.5">
            <span
              v-if="scope.status"
              class="inline-flex h-5 items-center gap-1 rounded border border-line bg-raised px-1.5 font-mono text-[0.6875rem] leading-none text-fg-2"
            >
              status:{{ linkedStatus }}
              <button
                type="button"
                class="inline-flex size-3.5 shrink-0 items-center justify-center rounded text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
                aria-label="Remove the linked status filter"
                @click="emit('clear-status')"
              >
                <X :size="10" :stroke-width="2" aria-hidden="true" />
              </button>
            </span>
            <span
              v-if="scope.category"
              class="inline-flex h-5 items-center gap-1 rounded border border-line bg-raised px-1.5 font-mono text-[0.6875rem] leading-none text-fg-2"
            >
              category:{{ linkedCategory }}
              <button
                type="button"
                class="inline-flex size-3.5 shrink-0 items-center justify-center rounded text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
                aria-label="Remove the linked category filter"
                @click="emit('clear-category')"
              >
                <X :size="10" :stroke-width="2" aria-hidden="true" />
              </button>
            </span>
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
                :aria-invalid="agentError !== null"
                :aria-describedby="agentError !== null ? 'memory-agent-id-error' : undefined"
                @input="agentError = null"
              >
            </label>
            <p v-if="agentError" id="memory-agent-id-error" class="text-[0.625rem] leading-4 text-warn" role="alert">
              {{ agentError }}
            </p>
            <button type="submit" class="ix-button-secondary h-8 self-start px-2.5 text-xs">Filter by ID</button>
          </form>

          <form class="flex min-w-0 flex-col gap-1" novalidate @submit.prevent="applySessionId">
            <label class="flex min-w-0 flex-col gap-1">
              <span class="ix-label">Source session</span>
              <input
                v-model="sessionIdInput"
                type="text"
                class="ix-input h-8 font-mono text-[0.6875rem]"
                placeholder="00000000-0000-4000-8000-000000000000"
                autocomplete="off"
                spellcheck="false"
                :aria-invalid="sessionError !== null"
                :aria-describedby="sessionError ? 'memory-session-id-error' : undefined"
                @input="sessionError = null"
              >
            </label>
            <p v-if="sessionError" id="memory-session-id-error" class="text-[0.625rem] leading-4 text-warn" role="alert">
              {{ sessionError }}
            </p>
            <button type="submit" class="ix-button-secondary h-8 self-start px-2.5 text-xs">Filter by session</button>
          </form>

          <p v-if="viewNote" class="rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3">
            {{ viewNote }}
          </p>
        </section>
      </div>
    </IxFacetPanel>
  </aside>
</template>
