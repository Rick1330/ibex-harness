<script setup lang="ts">
import { computed, nextTick, ref } from "vue"
import { Eye, MessagesSquare, ShieldCheck, Wrench } from "@lucide/vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import SessionTranscript from "./SessionTranscript.vue"
import SessionTurnInspector from "./SessionTurnInspector.vue"
import { useGovernShortcuts } from "@/composables/useGovernShortcuts"
import { useProposedConversation } from "@/lib/session-content"
import {
  memoryMismatch,
  proposedMismatch,
  transcriptTotals,
  transcriptTurns,
  turnMatches,
  turnStepLabel,
  turnTraceHref,
  useProposedSessionMemory,
  useSessionDetail,
} from "@/lib/session-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import { SESSION_EXTRACTION_NOTE, formatSessionLatency, sessionExtraction } from "@/lib/session-list"
import type { TranscriptTurn } from "@/lib/session-detail"
import type { OperatorSessionTurn } from "~~/shared/operator/contracts"

/**
 * The Conversation tab (board 15).
 *
 * Three sources, labelled where they render:
 * - the live session record for the model, the directive pointer and the title;
 * - the proposed conversation contract for the transcript, the recall references
 *   and the tool calls;
 * - the proposed memory contract for the memory writes a run of this session
 *   caused, joined on `origin_run_id` — a field the contract carries.
 *
 * The `Show` toggles only hide rows that exist; a toggle with nothing to show
 * stays enabled and says "0", so a reader can tell an empty lane from a hidden
 * one.
 */
const read = useSessionDetail()
const conversation = useProposedConversation()
const memory = useProposedSessionMemory()

const turns = computed(() =>
  transcriptTurns(conversation.data, { content: memory.content, events: memory.events }),
)
const totals = computed(() => transcriptTotals(turns.value))
const session = computed(() => read.session)
const agentName = computed(() => read.agentName)

const show = ref({ messages: true, recall: true, tools: true, writes: true, evidence: true })
const find = ref("")
const selectedId = ref<string | null>(null)
const selectedTurn = computed(() => {
  const list = turns.value
  if (list.length === 0) return null
  return list.find((turn) => turn.id === selectedId.value) ?? list[0]!
})
const visibleTurns = computed(() => turns.value.filter((turn) => turnMatches(turn, find.value)))

const mismatch = computed(() => (session.value ? proposedMismatch(conversation.data, session.value.id) : null))

/* The served record the transcript is attached to. Board 15 has no place for it
 * because the board assumes the transcript *is* the record; here the transcript
 * is proposed, so the real turn ledger — request id, tokens, latency and the
 * trace link — is stated under it rather than left to another tab. */
const recorded = computed<OperatorSessionTurn[]>(() => session.value?.turns ?? [])
const totalLatency = computed(() =>
  session.value ? formatSessionLatency(session.value.total_latency_ms) : "Not recorded",
)
const extraction = computed(() =>
  session.value ? sessionExtraction(session.value.last_extracted_turn, session.value.turn_count) : null,
)
const traceHref = (turn: OperatorSessionTurn): string | null =>
  turn.trace && session.value ? turnTraceHref(session.value.id, read.returnTo, turn.trace.trace_id) : null
const memoryNote = computed(() =>
  session.value ? memoryMismatch(conversation.data.session_id, session.value.id) : null,
)

const findInput = ref<HTMLInputElement | null>(null)
const jumpTo = ref("")
const inspectorOpen = ref(true)

useGovernShortcuts({
  onSearch: () => findInput.value?.focus(),
  onEscape: () => {
    find.value = ""
  },
})

const toggles = computed(() => [
  { key: "messages" as const, label: "Messages", count: totals.value.messages, icon: MessagesSquare },
  { key: "recall" as const, label: "Recall", count: totals.value.recalls, icon: null },
  { key: "tools" as const, label: "Tools", count: totals.value.tools, icon: Wrench },
  { key: "writes" as const, label: "Memory writes", count: totals.value.writes, icon: null },
  { key: "evidence" as const, label: "Evidence", count: totals.value.withEvidence, icon: ShieldCheck },
])

function toggle(key: keyof typeof show.value): void {
  show.value = { ...show.value, [key]: !show.value[key] }
}

async function onJump(value: string): Promise<void> {
  jumpTo.value = value
  const turn = turns.value.find((entry) => String(entry.number) === value)
  if (!turn) return
  selectedId.value = turn.id
  await nextTick()
  if (!import.meta.client) return
  document
    .querySelector(`[data-turn="${CSS.escape(turn.id)}"]`)
    ?.scrollIntoView({ block: "center", behavior: "smooth" })
}

async function onStep(turn: TranscriptTurn): Promise<void> {
  find.value = ""
  await onJump(String(turn.number))
}
</script>

<template>
  <div role="tabpanel" aria-label="Conversation" class="flex min-w-0 flex-col gap-3">
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-[0.78125rem] text-fg-3">Show</span>
      <IxChip
        v-for="entry in toggles"
        :key="entry.key"
        as="button"
        :active="show[entry.key]"
        :icon="entry.icon ?? undefined"
        @click="toggle(entry.key)"
      >
        {{ entry.label }}
        <span class="font-mono text-xs text-fg-3" aria-hidden="true">{{ formatGovernNumber(entry.count) }}</span>
      </IxChip>
      <IxChip
        :title="
          totals.errors === 0
            ? 'No errored tool call is recorded in the proposed contract'
            : 'Errored tool calls stay visible; this is a count, not a filter'
        "
      >
        Errors
        <span
          class="font-mono text-xs"
          :class="totals.errors === 0 ? 'text-fg-3' : 'text-crit-ink'"
          aria-hidden="true"
        >{{ formatGovernNumber(totals.errors) }}</span>
      </IxChip>

      <span class="min-w-2 flex-1" />

      <label class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2">
        <span class="sr-only">Find in conversation</span>
        <input
          ref="findInput"
          v-model="find"
          type="search"
          placeholder="Find in conversation"
          class="h-5 w-40 border-0 bg-transparent text-[0.78125rem] text-fg-1 outline-none placeholder:text-fg-3"
          aria-label="Find in conversation"
        >
        <kbd class="font-mono text-[0.6875rem] text-fg-3" aria-hidden="true">/</kbd>
      </label>

      <label class="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2">
        <span class="text-[0.78125rem] text-fg-3">Jump to turn</span>
        <select
          class="h-5 cursor-pointer border-0 bg-transparent font-mono text-[0.78125rem] text-fg-1 outline-none"
          aria-label="Jump to turn"
          :value="jumpTo"
          @change="onJump(($event.target as HTMLSelectElement).value)"
        >
          <option value="">{{ turns.length === 0 ? "—" : `1–${turns[turns.length - 1]!.number}` }}</option>
          <option v-for="turn in turns" :key="turn.id" :value="String(turn.number)">Turn {{ turn.number }}</option>
        </select>
      </label>

      <IxChip :icon="Eye" :title="'Redaction is applied by the capture policy, not by a view control'">
        Redact PII
      </IxChip>
    </div>

    <p
      v-if="mismatch || memoryNote"
      class="rounded-lg border border-dashed border-line-strong px-3 py-2 text-xs leading-5 text-fg-3"
      role="note"
    >
      Proposed fixture does not match this session.
    </p>

    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
      <IxPanel title="Transcript" sub="reconstructed from turn capture" :heading-level="2">
        <template #actions>
          <IxProposedChip subject="message content" />
        </template>

        <div class="flex flex-col gap-3">
          <div v-if="turns.length" class="turn-steps">
            <button
              v-for="turn in turns"
              :key="turn.id"
              type="button"
              :aria-label="`Jump to exchange ${turn.number}`"
              :aria-pressed="selectedTurn?.id === turn.id"
              @click="onStep(turn)"
            >
              <b>T{{ turn.number }}</b>
              <span class="turn-step-label">{{ turnStepLabel(turn) }}</span>
            </button>
          </div>
          <p v-if="visibleTurns.length === 0 && find.trim()" class="py-6 text-center text-sm text-fg-3">
            No turn matches “{{ find }}”. {{ turns.length }} turns are loaded.
          </p>
          <SessionTranscript
            v-else
            :turns="visibleTurns"
            :model="session?.model ?? 'model not recorded'"
            :agent-name="agentName"
            :show="show"
            :selected-id="selectedTurn?.id ?? null"
            @select="selectedId = $event"
          />
          <div class="flex flex-col gap-1.5 border-t border-line-subtle pt-2">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h3 class="text-xs font-medium text-fg-2">Recorded turns</h3>
            </div>
            <ul class="flex flex-col gap-1">
              <li
                v-for="turn in recorded"
                :key="turn.id"
                class="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[0.6875rem] text-fg-3"
              >
                <span class="text-fg-2">T{{ turn.turn_index + 1 }}</span>
                <span>{{ turn.request_id }}</span>
                <span>
                  {{ formatGovernNumber(turn.input_tokens) }} / {{ formatGovernNumber(turn.output_tokens) }} tok
                </span>
                <span>{{ formatSessionLatency(turn.latency_ms) }}</span>
                <NuxtLink
                  v-if="turn.trace"
                  :to="traceHref(turn) ?? '/explore'"
                  class="rounded-sm text-fg-2 underline decoration-line-strong underline-offset-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                  {{ turn.trace.trace_id }}
                </NuxtLink>
                <span v-else>no trace</span>
              </li>
              <li v-if="recorded.length === 0" class="text-[0.6875rem] text-fg-3">
                No turn checkpoint is recorded for this session.
              </li>
            </ul>
            <dl class="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-3 gap-y-0.5 text-[0.6875rem]">
              <dt class="text-fg-3">Total turn latency</dt>
              <dd class="m-0 font-mono text-fg-2">{{ totalLatency }} · summed over the recorded turn rows</dd>
              <dt class="text-fg-3">Extracted to</dt>
              <dd class="m-0 font-mono text-fg-2">{{ extraction?.label ?? "Not recorded" }}</dd>
            </dl>
            <p class="text-[0.6875rem] leading-4 text-fg-3">{{ SESSION_EXTRACTION_NOTE }}</p>
          </div>
        </div>
      </IxPanel>

      <IxPanel
        id="session-turn-inspector"
        title="Turn inspector"
        sub="what the model saw, and why"
        :heading-level="2"
        class="min-w-0"
        :class="inspectorOpen ? '' : 'hidden xl:flex'"
      >
        <template #actions>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-7 items-center px-2 text-xs xl:hidden"
            :aria-expanded="inspectorOpen"
            aria-controls="session-turn-inspector"
            @click="inspectorOpen = !inspectorOpen"
          >
            {{ inspectorOpen ? "Hide" : "Show" }}
          </button>
        </template>
        <SessionTurnInspector
          v-if="selectedTurn"
          :turn="selectedTurn"
          :first-turn="turns[0] ?? selectedTurn"
          :model="session?.model ?? 'model not recorded'"
          :directive-id="session?.directive_version_id ?? null"
          :agent-name="agentName"
        />
        <p v-else class="py-6 text-sm text-fg-3">No turn is available to inspect.</p>
      </IxPanel>
    </div>
  </div>
</template>

<style scoped>
.turn-steps {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(140px, 100%), 1fr));
  gap: 6px;
  padding-bottom: 3px;
}

.turn-steps button {
  display: flex;
  min-width: 0;
  min-height: 36px;
  align-items: center;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  padding: 0.375rem 0.625rem;
  background: transparent;
  color: var(--ix-fg-2);
  font-size: 12px;
  line-height: 1.25rem;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
  transition: background-color 120ms ease, border-color 120ms ease, color 120ms ease;
}

.turn-steps button:hover {
  border-color: var(--ix-line-strong);
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}

.turn-steps button[aria-pressed="true"] {
  border-color: var(--ix-line-strong);
  background: var(--ix-raised);
  color: var(--ix-fg-1);
  box-shadow: inset 3px 0 0 var(--ix-oxide);
}

.turn-steps button:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}

.turn-steps b {
  margin-right: 6px;
  font-family: var(--font-mono);
  font-weight: 600;
  color: var(--ix-fg-1);
}

.turn-step-label {
  min-width: 0;
}
</style>
