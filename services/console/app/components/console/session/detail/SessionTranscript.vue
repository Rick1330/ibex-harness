<script setup lang="ts">
import { computed } from "vue"
import { Bot, Database, Plus, ShieldCheck, Wrench } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import { formatGovernClockSeconds } from "@/lib/govern-format"
import { shortId } from "@/lib/session-list"
import type { TranscriptTurn } from "@/lib/session-detail"

/**
 * The transcript (board 15, left panel).
 *
 * Every row is a field the proposed conversation or memory contract carries: the
 * turn's own timestamps and latency, its messages (or the reason their text is
 * withheld), its retrieval references, its tool calls, and the memory writes the
 * proposed memory events attribute to this turn's run. Nothing is reconstructed:
 * a turn with no retrieval reference says so by rendering no recall row.
 */
const props = defineProps<{
  turns: TranscriptTurn[]
  model: string
  agentName: string | null
  show: { messages: boolean; recall: boolean; tools: boolean; writes: boolean; evidence: boolean }
  selectedId: string | null
}>()

const emit = defineEmits<{ select: [id: string] }>()

const turnsWithMessages = computed(() => props.turns.filter((turn) => turn.promptMessages.length + turn.replyMessages.length > 0))

function recallLabel(turn: TranscriptTurn): string {
  const total = turn.recalls.length
  const injected = turn.recalls.filter((recall) => recall.injected).length
  if (total === 0) return "No memory recalled"
  return `Recalled ${total} ${total === 1 ? "memory" : "memories"}, ${injected} injected`
}

function metaLine(turn: TranscriptTurn): string {
  const parts = [formatGovernClockSeconds(turn.startedAt), turn.latencyLabel]
  if (turn.recalls.length > 0) parts.push(`${turn.recalls.length} recalled`)
  if (turn.writes.length > 0) parts.push("memory written")
  return parts.join(" · ")
}
</script>

<template>
  <div class="flex flex-col gap-3.5">
    <p
      v-if="turnsWithMessages.length === 0"
      class="rounded-lg border border-dashed border-line-strong px-3 py-6 text-center text-sm text-fg-3"
    >
      The proposed conversation contract holds no message for this session.
    </p>

    <article
      v-for="turn in turns"
      :key="turn.id"
      class="flex flex-col gap-3"
      :data-turn="turn.id"
      :aria-label="`Turn ${turn.number}`"
    >
      <div class="flex items-center gap-3">
        <button
          type="button"
          class="rounded-md border border-line bg-raised px-2 py-0.5 font-mono text-xs text-fg-2 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          :class="{ 'border-line-strong text-fg-1': turn.id === selectedId }"
          :aria-pressed="turn.id === selectedId"
          :aria-label="`Inspect turn ${turn.number}`"
          @click="emit('select', turn.id)"
        >
          TURN {{ turn.number }}
        </button>
        <div class="h-px flex-1 bg-line-subtle" />
        <span class="font-mono text-[0.71875rem] whitespace-nowrap text-fg-3">{{ metaLine(turn) }}</span>
      </div>

      <template v-if="show.messages">
        <div
          v-for="message in turn.promptMessages.filter((entry) => entry.role === 'system')"
          :key="message.id"
          class="ml-[2.625rem] flex flex-col gap-1"
        >
          <span class="font-mono text-[0.6875rem] text-fg-3">system · {{ message.tokens }} tok</span>
          <p
            v-if="message.content"
            class="max-w-[56rem] rounded-[10px] border border-line-subtle bg-surface px-3 py-2 text-[0.8125rem] leading-5 text-fg-2"
          >
            {{ message.content }}
          </p>
          <p v-else class="text-[0.6875rem] text-fg-3">Text withheld · {{ message.withheld }}</p>
        </div>

        <div
          v-for="message in turn.promptMessages.filter((entry) => entry.role === 'user')"
          :key="message.id"
          class="flex items-start gap-3"
        >
          <span
            class="mt-0.5 inline-flex size-[1.875rem] shrink-0 items-center justify-center rounded-full border border-line bg-raised font-mono text-[0.6875rem] text-fg-2"
            aria-hidden="true"
          >USR</span>
          <div class="flex min-w-0 flex-col gap-1">
            <div class="flex flex-wrap items-center gap-2">
              <b class="text-[0.8125rem] font-medium text-fg-1">User</b>
              <span class="font-mono text-[0.71875rem] text-fg-3">
                {{ formatGovernClockSeconds(message.at) }} · {{ message.tokens }} tok
              </span>
            </div>
            <p
              v-if="message.content"
              class="max-w-[56rem] rounded-[10px] border border-line bg-raised px-3.5 py-2.5 text-sm leading-[1.3rem] text-fg-1"
            >
              {{ message.content }}
            </p>
            <p
              v-else
              class="max-w-[56rem] rounded-[10px] border border-dashed border-line-strong px-3.5 py-2.5 text-[0.8125rem] leading-5 text-fg-3"
            >
              Content withheld · {{ message.withheld }}
            </p>
          </div>
        </div>
      </template>

      <div v-if="show.recall" class="flex flex-wrap items-center gap-2.5 pl-[2.625rem] text-[0.8125rem] text-fg-2">
        <Database :size="15" :stroke-width="1.9" class="shrink-0 text-memory" aria-hidden="true" />
        <span class="min-w-0">{{ recallLabel(turn) }}</span>
        <span
          v-for="recall in turn.recalls"
          :key="`${turn.id}-${recall.memoryId}-${recall.rank}`"
          class="inline-flex h-[1.375rem] max-w-[24rem] items-center gap-1.5 truncate rounded-md border px-2 text-xs"
          :class="
            recall.injected
              ? 'border-memory/40 bg-memory-tint text-memory-ink'
              : 'border-line bg-surface text-fg-3'
          "
          :title="`${recall.memoryId} · rank ${recall.rank} · score ${recall.score.toFixed(2)}${recall.injected ? ' · injected' : ' · not injected'}`"
        >
          <span class="min-w-0 truncate">{{ recall.text ?? shortId(recall.memoryId) }}</span>
          <span class="shrink-0 font-mono text-[0.6875rem] text-fg-2" aria-hidden="true">{{ recall.score.toFixed(2) }}</span>
        </span>
      </div>

      <div
        v-for="call in show.tools ? turn.tools : []"
        :key="call.id"
        class="flex flex-wrap items-center gap-2.5 pl-[2.625rem] text-[0.8125rem] text-fg-2"
      >
        <Wrench :size="15" :stroke-width="1.9" class="shrink-0 text-span-tool" aria-hidden="true" />
        <span class="font-mono text-fg-1">{{ call.name }}</span>
        <span class="text-fg-3">arguments not exposed</span>
        <IxBadge :tone="call.status === 'ok' ? 'ok' : 'crit'">{{ call.status }}</IxBadge>
        <span class="font-mono text-[0.71875rem] text-fg-3">{{ call.durationLabel }}</span>
      </div>

      <div
        v-for="write in show.writes ? turn.writes : []"
        :key="write.id"
        class="flex flex-wrap items-center gap-2.5 pl-[2.625rem] text-[0.8125rem] text-fg-2"
      >
        <Plus :size="15" :stroke-width="1.9" class="shrink-0 text-memory" aria-hidden="true" />
        <span class="min-w-0">
          {{ write.type }} memory
          <span v-if="write.text" class="text-fg-1">“{{ write.text }}”</span>
          <span v-else class="text-fg-3">{{ shortId(write.memoryId) }} · text not in the proposed contract</span>
        </span>
        <IxBadge tone="memory" :detail="write.confidence === null ? undefined : `conf ${write.confidence.toFixed(2)}`">
          {{ write.type }}
        </IxBadge>
        <span class="font-mono text-[0.71875rem] text-fg-3">{{ formatGovernClockSeconds(write.at) }}</span>
      </div>

      <template v-if="show.messages">
        <div
          v-for="message in turn.replyMessages.filter((entry) => entry.role === 'assistant')"
          :key="message.id"
          class="flex items-start gap-3"
        >
          <span
            class="mt-0.5 inline-flex size-[1.875rem] shrink-0 items-center justify-center rounded-lg bg-accent-tint text-info-ink"
            aria-hidden="true"
          >
            <Bot :size="16" :stroke-width="1.9" />
          </span>
          <div class="flex min-w-0 flex-col gap-1">
            <div class="flex flex-wrap items-center gap-2">
              <b class="text-[0.8125rem] font-medium text-fg-1">{{ agentName ?? "Assistant" }}</b>
              <span class="font-mono text-[0.71875rem] text-fg-3">
                {{ model }} · {{ turn.latencyLabel }} · {{ message.tokens }} tok
              </span>
            </div>
            <p
              v-if="message.content"
              class="max-w-[56rem] rounded-[10px] border border-line border-l-2 border-l-accent bg-surface px-3.5 py-2.5 text-sm leading-[1.3rem] text-fg-1"
            >
              {{ message.content }}
            </p>
            <p
              v-else
              class="max-w-[56rem] rounded-[10px] border border-dashed border-line-strong px-3.5 py-2.5 text-[0.8125rem] leading-5 text-fg-3"
            >
              Content withheld · {{ message.withheld }}
            </p>
          </div>
        </div>
      </template>

      <div
        v-if="show.evidence"
        class="flex flex-wrap items-center gap-2.5 pl-[2.625rem] text-[0.8125rem] text-fg-2"
      >
        <ShieldCheck :size="15" :stroke-width="1.9" class="shrink-0 text-fg-3" aria-hidden="true" />
        <template v-if="turn.runId">
          <IxBadge :tone="turn.status === 'completed' ? 'ok' : turn.status === 'errored' ? 'crit' : 'neutral'">
            {{ turn.status }}
          </IxBadge>
          <span class="font-mono text-[0.71875rem] text-fg-3">run {{ shortId(turn.runId) }}</span>
        </template>
        <span v-else class="text-fg-3">No run is recorded for this turn in the proposed contract.</span>
      </div>
    </article>
  </div>
</template>
