<script setup lang="ts">
import { computed, ref } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxTabs from "@/components/ix/IxTabs.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import { shortId } from "@/lib/session-list"
import type { TranscriptTurn } from "@/lib/session-detail"

/**
 * The turn inspector (board 15, right panel).
 *
 * It answers "what did the model see, and why" for one turn of the proposed
 * conversation contract. The Summary, Recall and Response views read that
 * contract; the Request view has no field at all (the contract stores what was
 * said, not the assembled provider payload), so it renders the not-exposed
 * marker rather than an empty code block.
 */
type KvItem = { label: string; value?: string | number | null; mono?: boolean }

const props = defineProps<{
  turn: TranscriptTurn
  /** The first turn, for the compare strip. */
  firstTurn: TranscriptTurn
  model: string
  directiveId: string | null
  agentName: string | null
}>()

type InspectorTab = "summary" | "recall" | "request" | "response" | "evidence"

const tab = ref<InspectorTab>("summary")
const tabs = [
  { value: "summary", label: "Summary" },
  { value: "recall", label: "Recall" },
  { value: "request", label: "Request" },
  { value: "response", label: "Response" },
  { value: "evidence", label: "Evidence" },
]

const comparing = ref(false)
const isFirst = computed(() => props.turn.id === props.firstTurn.id)

function tokenSum(messages: TranscriptTurn["promptMessages"]): number {
  return messages.reduce((total, message) => total + message.tokens, 0)
}

const promptTokens = computed(() => tokenSum(props.turn.promptMessages))
const replyTokens = computed(() => tokenSum(props.turn.replyMessages))
const firstTurnPromptTokens = computed(() => tokenSum(props.firstTurn.promptMessages))
const injected = computed(() => props.turn.recalls.filter((recall) => recall.injected).length)

const summaryItems = computed<KvItem[]>(() => [
  { label: "Model", value: props.model, mono: true },
  { label: "Latency", value: props.turn.latencyLabel, mono: true },
  { label: "Prompt tokens", value: formatGovernNumber(promptTokens.value), mono: true },
  { label: "Reply tokens", value: formatGovernNumber(replyTokens.value), mono: true },
  {
    label: "Recalled",
    value: props.turn.recalls.length === 0
      ? "none"
      : `${formatGovernNumber(props.turn.recalls.length)} ${props.turn.recalls.length === 1 ? "reference" : "references"} · ${formatGovernNumber(injected.value)} injected`,
    mono: true,
  },
  {
    label: "Tools",
    value: props.turn.tools.length === 0
      ? "none"
      : props.turn.tools.map((call) => `${call.name} (${call.status})`).join(", "),
    mono: true,
  },
  { label: "Directive", value: props.directiveId ? shortId(props.directiveId) : "Not pinned", mono: true },
])

const compareItems = computed<KvItem[]>(() => [
  { label: "Latency", value: `${props.firstTurn.latencyLabel} → ${props.turn.latencyLabel}`, mono: true },
  {
    label: "Prompt tokens",
    value: `${formatGovernNumber(firstTurnPromptTokens.value)} → ${formatGovernNumber(promptTokens.value)}`,
    mono: true,
  },
  {
    label: "Recalled",
    value: `${formatGovernNumber(props.firstTurn.recalls.length)} → ${formatGovernNumber(props.turn.recalls.length)}`,
    mono: true,
  },
])

const responseMessages = computed(() => props.turn.replyMessages.filter((message) => message.role === "assistant"))

/** Only a served run id is a real destination; a proposed id would 404. */
const runHref = computed(() => {
  const runId = props.turn.runId
  if (!runId) return null
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
  return uuid.test(runId) ? `/explore/r/${encodeURIComponent(runId)}` : null
})
</script>

<template>
  <div class="flex min-w-0 flex-col gap-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <span class="rounded-md border border-line bg-raised px-2 py-0.5 font-mono text-xs text-fg-1">
          TURN {{ turn.number }}
        </span>
        <span class="text-xs text-fg-3">selected</span>
      </div>
      <IxBadge :tone="turn.status === 'completed' ? 'ok' : turn.status === 'errored' ? 'crit' : 'neutral'">
        {{ turn.status }}
      </IxBadge>
    </div>

    <IxTabs
      :tabs="tabs"
      :model-value="tab"
      label="Turn inspector views"
      @update:model-value="tab = $event as InspectorTab"
    />

    <div v-if="tab === 'summary'" class="flex flex-col gap-3">
      <IxKv :items="summaryItems" label="Turn summary" />
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          :disabled="isFirst"
          :title="isFirst ? 'This is turn 1' : 'Compare the figures of turn 1 with this turn'"
          :aria-pressed="comparing"
          @click="comparing = !comparing"
        >
          {{ comparing ? "Hide comparison" : "Compare with turn 1" }}
        </button>
        <NuxtLink
          v-if="runHref"
          :to="runHref"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
        >
          Open run
          <ArrowUpRight :size="13" :stroke-width="2" aria-hidden="true" />
        </NuxtLink>
        <span v-else class="text-[0.6875rem] text-fg-3">
          {{ turn.runId ? "This turn's run id is proposed, not a served run." : "No run is recorded for this turn." }}
        </span>
      </div>
      <IxKv v-if="comparing && !isFirst" :items="compareItems" label="Turn 1 compared with this turn" />
    </div>

    <div v-else-if="tab === 'recall'" class="flex flex-col gap-2.5">
      <p v-if="turn.recalls.length === 0" class="text-xs text-fg-3">
        No memory reference is recorded for this turn in the proposed conversation contract.
      </p>
      <template v-else>
        <div class="flex items-center justify-between text-xs text-fg-3">
          <span class="font-medium text-fg-2">Recall candidates</span>
          <span>rank · score · injected</span>
        </div>
        <div
          v-for="recall in turn.recalls"
          :key="`${turn.id}-rank-${recall.rank}`"
          class="flex items-center gap-2 text-[0.8125rem]"
        >
          <span class="w-4 shrink-0 font-mono text-memory" :aria-label="recall.injected ? 'injected' : 'not injected'">
            {{ recall.injected ? "✓" : "·" }}
          </span>
          <span class="min-w-0 flex-1 truncate text-fg-2">
            {{ recall.text ?? `${shortId(recall.memoryId)} · text not in the proposed contract` }}
          </span>
          <span class="h-1.5 w-16 shrink-0 overflow-hidden rounded-full bg-raised" aria-hidden="true">
            <span
              class="block h-full rounded-full bg-memory"
              :style="{ width: `${Math.round(recall.score * 100)}%` }"
            />
          </span>
          <span class="w-10 shrink-0 text-right font-mono text-xs text-fg-3">{{ recall.score.toFixed(2) }}</span>
        </div>
        <p class="text-[0.6875rem] leading-4 text-fg-3">
          The contract lists what was retrieved. It carries no candidate total and no score threshold, so none is
          shown.
        </p>
      </template>
    </div>

    <div v-else-if="tab === 'request'" class="flex flex-col gap-2.5">
      <IxNotExposed
        label="Request sent to model"
        reason="the assembled provider payload is not in the proposed conversation contract"
        source="v2-contracts/conversation#request"
      />
      <p class="text-[0.6875rem] leading-4 text-fg-3">
        The console shows what the memory contract attributes to this turn — the recall references, the tool calls and
        the memory writes — but not the byte-for-byte prompt.
      </p>
    </div>

    <div v-else-if="tab === 'response'" class="flex flex-col gap-2.5">
      <p v-if="responseMessages.length === 0" class="text-xs text-fg-3">No assistant message is recorded for this turn.</p>
      <div v-for="message in responseMessages" :key="message.id" class="flex flex-col gap-1">
        <span class="font-mono text-[0.6875rem] text-fg-3">{{ agentName ?? "Assistant" }} · {{ message.tokens }} tok</span>
        <p
          v-if="message.content"
          class="rounded-[10px] border border-line border-l-2 border-l-accent bg-surface px-3 py-2 text-[0.8125rem] leading-5 text-fg-1"
        >
          {{ message.content }}
        </p>
        <p v-else class="rounded-[10px] border border-dashed border-line-strong px-3 py-2 text-xs text-fg-3">
          Content withheld · {{ message.withheld }}
        </p>
      </div>
    </div>

    <div v-else class="flex flex-col gap-2.5">
      <IxKv
        :items="[
          { label: 'Run', value: turn.runId ?? 'Not recorded', mono: true },
          { label: 'Turn status', value: turn.status, mono: true },
          { label: 'Evidence completeness', value: null },
        ]"
        label="Turn evidence"
      >
        <template #value="{ item }">
          <span v-if="item.label === 'Evidence completeness'" class="text-fg-3">not exposed</span>
          <template v-else>{{ item.value }}</template>
        </template>
      </IxKv>
      <IxNotExposed
        label="Run completeness"
        reason="the proposed conversation turn carries a run id, not the run's evidence record"
        source="v2-contracts/conversation"
      />
      <NuxtLink
        v-if="runHref"
        :to="runHref"
        class="ix-button-secondary inline-flex h-8 w-fit items-center gap-1.5 px-2.5 text-xs"
      >
        Open run
        <ArrowUpRight :size="13" :stroke-width="2" aria-hidden="true" />
      </NuxtLink>
    </div>
  </div>
</template>
