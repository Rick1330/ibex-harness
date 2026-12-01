<script setup lang="ts">
import { computed } from "vue"
import { ArrowDown, ArrowUpRight, Bot, Wrench } from "@lucide/vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import LiveSessionStatusPill from "@/components/console/session/live/LiveSessionStatusPill.vue"
import SessionNotExposedChip from "./SessionNotExposedChip.vue"
import { formatGovernClock } from "@/lib/govern-format"
import type { SessionRow } from "@/lib/session-view"

/**
 * The Preview panel (board 14, 470px).
 *
 * Everything it shows is either the live metadata row (status, id, agent, turns,
 * tokens, when) or the proposed conversation (title, first/last message, recall
 * and tool rows). It never invents a value: a row with no proposed conversation
 * says which level of the recognition ladder is missing instead of showing a
 * skeleton that looks like content.
 *
 * `j`/`k` and `Enter` are handled by the page, which owns the selection; this
 * panel only renders the selected row.
 */
const props = defineProps<{ row: SessionRow | null; returnTo: string }>()

const href = computed(() =>
  props.row ? `/sessions/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}` : "#",
)

const content = computed(() => props.row?.content ?? null)

const hasMessages = computed(
  () =>
    props.row?.contentMode === "full_content" &&
    content.value !== null &&
    (content.value.firstUserMessage !== null || content.value.lastAssistantMessage !== null),
)

const initials = computed(() => {
  const name = props.row?.agentName ?? props.row?.agentSlug ?? "Agent"
  return name.slice(0, 1).toUpperCase()
})

const recalledLabel = computed(() => {
  const count = content.value?.recalledCount ?? 0
  return count === 1 ? "Recalled 1 memory" : `Recalled ${count.toLocaleString("en-US")} memories`
})

const memoryRows = computed(() => {
  const value = content.value
  if (!value) return []
  return [
    ...value.recalls.slice(0, 3).map((recall) => ({
      key: `recall-${recall.turnIndex}-${recall.memoryId}`,
      turn: recall.turnIndex + 1,
      kind: "recalled" as const,
      text: recall.memoryId,
      detail: `rank ${recall.rank}${recall.injected ? " · injected" : " · not injected"}`,
    })),
    ...value.calls.slice(0, 3).map((call) => ({
      key: `call-${call.turnIndex}-${call.name}`,
      turn: call.turnIndex + 1,
      kind: "called" as const,
      text: call.name,
      detail: call.status,
    })),
  ]
})
</script>

<template>
  <div class="flex min-w-0 flex-col gap-3">
    <template v-if="row">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex min-w-0 items-center gap-2">
          <LiveSessionStatusPill :status="row.status" />
          <span class="truncate font-mono text-xs text-fg-3" :title="row.id">{{ row.shortId }}</span>
        </div>
        <NuxtLink
          :to="href"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          aria-label="Open this session"
        >
          Open
          <ArrowUpRight :size="13" :stroke-width="2" aria-hidden="true" />
        </NuxtLink>
      </div>

      <h3 class="text-base leading-6 font-semibold text-fg-1 text-pretty">
        {{ content?.title ?? `Session ${row.shortId}` }}
      </h3>

      <div class="flex flex-wrap items-center gap-2 text-xs text-fg-2">
        <span class="inline-flex items-center gap-1.5">
          <span
            class="inline-flex size-5 shrink-0 items-center justify-center rounded-md bg-accent-tint font-mono text-[0.625rem] font-semibold text-info-ink"
            aria-hidden="true"
          >{{ initials }}</span>
          <span class="truncate">{{ row.agentName ?? row.agentSlug ?? row.shortId }}</span>
        </span>
        <SessionNotExposedChip label="user" reason="not in this contract" source="operator.sessions.read.v1" />
        <span class="rounded-md border border-line bg-raised px-1.5 py-0.5 font-mono text-[0.6875rem] text-fg-2">
          {{ row.turnsLabel }} {{ row.turnsLabel === "1" ? "turn" : "turns" }} · {{ row.tokensLabelShort }} tok
        </span>
      </div>

      <div class="flex items-center justify-between gap-2">
        <span class="text-xs text-fg-3">First and last message</span>
        <IxProposedChip subject="message content" />
      </div>

      <div v-if="hasMessages && content" class="flex flex-col gap-2.5">
        <div v-if="content.firstUserMessage" class="flex items-start gap-3">
          <span
            class="mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-full border border-line bg-raised font-mono text-[0.625rem] text-fg-2"
            aria-hidden="true"
          >USR</span>
          <div class="flex min-w-0 flex-col gap-1">
            <div class="flex items-center gap-2">
              <span class="text-xs font-medium text-fg-1">User</span>
              <span class="font-mono text-[0.6875rem] text-fg-3">{{ formatGovernClock(content.firstUserMessage.at) }}</span>
            </div>
            <p class="rounded-[10px] border border-line bg-raised px-3 py-2 text-sm leading-5 text-fg-1">
              {{ content.firstUserMessage.content }}
            </p>
          </div>
        </div>

        <div
          v-if="content.firstUserMessage"
          class="ml-[2.6rem] flex items-center gap-2 text-xs text-fg-2"
        >
          <ArrowDown :size="15" :stroke-width="1.9" class="shrink-0 text-memory" aria-hidden="true" />
          <span class="min-w-0 flex-1 truncate">{{ recalledLabel }}</span>
        </div>

        <div v-if="content.lastAssistantMessage" class="flex items-start gap-3">
          <span
            class="mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-md bg-accent-tint text-info-ink"
            aria-hidden="true"
          >
            <Bot :size="15" :stroke-width="1.9" />
          </span>
          <div class="flex min-w-0 flex-col gap-1">
            <div class="flex items-center gap-2">
              <span class="text-xs font-medium text-fg-1">{{ row.agentName ?? "Agent" }}</span>
              <span class="font-mono text-[0.6875rem] text-fg-3">{{ formatGovernClock(content.lastAssistantMessage.at) }}</span>
            </div>
            <p class="rounded-[10px] border border-line border-l-2 border-l-accent bg-surface px-3 py-2 text-sm leading-5 text-fg-1">
              {{ content.lastAssistantMessage.content }}
            </p>
          </div>
        </div>
        <IxSourceLabel source="v2-contracts/conversation" title="Proposed conversation contract; no route serves it yet" />
      </div>

      <div v-else class="flex flex-col gap-2">
        <IxNotExposed label="First message" reason="not captured" source="capture policy" />
        <IxNotExposed label="Last message" reason="not captured" source="capture policy" />
        <p class="text-[0.6875rem] leading-4 text-fg-3">
          A metadata-only agent stores ids, turn counts, tokens and timings. There is no message text to reveal, so the
          panel shows the record without one.
        </p>
      </div>

      <div class="flex items-center justify-between gap-2 border-t border-line-subtle pt-2.5">
        <span class="text-xs text-fg-3">Memory activity</span>
        <IxProposedChip subject="memory activity" />
      </div>

      <div v-if="memoryRows.length > 0" class="flex flex-col gap-1">
        <div
          v-for="entry in memoryRows"
          :key="entry.key"
          class="flex items-center gap-2 text-xs text-fg-2"
        >
          <ArrowDown
            v-if="entry.kind === 'recalled'"
            :size="14"
            :stroke-width="1.9"
            class="shrink-0 text-memory"
            aria-hidden="true"
          />
          <Wrench v-else :size="14" :stroke-width="1.9" class="shrink-0 text-span-tool" aria-hidden="true" />
          <span class="min-w-0 flex-1 truncate">
            <span class="font-mono text-[0.6875rem] text-fg-3">T{{ entry.turn }}</span>
            {{ entry.kind }} {{ entry.text }}
          </span>
          <span class="shrink-0 font-mono text-[0.6875rem] text-fg-3">{{ entry.detail }}</span>
        </div>
        <IxNotExposed
          label="Memory text"
          reason="not in the proposed conversation contract"
          source="v2-contracts/memory"
        />
      </div>

      <div v-else class="text-xs text-fg-3">
        No recall or tool call is recorded in the proposed conversation for this session.
      </div>
    </template>

    <div v-else class="flex flex-col items-start gap-1 py-6">
      <p class="text-sm font-medium text-fg-1">Select a session</p>
      <p class="text-xs leading-5 text-fg-3">
        Move with <kbd class="font-mono">j</kbd> and <kbd class="font-mono">k</kbd>, open with
        <kbd class="font-mono">Enter</kbd>.
      </p>
    </div>
  </div>
</template>
