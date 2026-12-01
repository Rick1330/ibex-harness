<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue"
import { Copy, Link2 } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxChip from "@/components/ix/IxChip.vue"
import SessionTabs from "@/components/console/session/detail/SessionTabs.vue"
import LiveSessionStatusPill from "./LiveSessionStatusPill.vue"
import {
  SESSION_NEIGHBOUR_REASON,
  SESSION_POSITION_REASON,
  SESSION_POSITION_SOURCE,
  SESSION_TABS,
  sessionHeaderChips,
  sessionTabHrefs,
  type SessionTabId,
} from "@/lib/session-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import type { PublicOperatorSessionRecordDetail } from "~~/shared/operator/public"

/**
 * The session detail shell (boards 15–19).
 *
 * One entity header, one tab row, one slot for the routed tab. The header is the
 * same on every tab; only the `h1` changes (the conversation title when the
 * proposed contract covers this session, the record id on Raw and on a session
 * the proposed contract does not cover).
 *
 * The header reuses `ConsolePageHeader` so the contract, the scope, the verdict
 * and the limitations stay reachable in the About disclosure — the same honesty
 * surface every other console page carries. The entity chips sit in its body
 * slot, and no paragraph is rendered there, which is what keeps the disclosure
 * the only prose in the header.
 *
 * Two board affordances cannot be honoured by this contract, and both say so
 * instead of pretending: the list position (`1 of 2,931`) and `Prev`/`Next` need
 * an ordering and a neighbour the session read does not return. They render
 * disabled with the reason attached, not as dead links.
 */
const props = defineProps<{
  sessionId: string
  session: PublicOperatorSessionRecordDetail | null
  returnTo: string
  tab: SessionTabId
  /** The `h1`: the conversation title, the record id on Raw, or the record id. */
  title: string
  agentName: string | null
  /** Distinct memories the proposed contract reports, or null when it has none. */
  memoryCount: number | null
  loading: boolean
}>()

const HEADER_NOTES = [
  {
    lead: "What this contract does not carry.",
    body: "Message content, hashes, and provider request ids are not part of this contract and are not shown.",
  },
  {
    lead: "Where the transcript comes from.",
    body: "The transcript renders the proposed conversation contract (v2-contracts/conversation). No route serves message content, so it is labelled proposed and is never presented as this session's capture.",
  },
  {
    lead: "Delivery is not claimed.",
    body: "The per-turn capture ratio covers the checkpoint and the run record. Delivery to the projection sinks is organization-wide and has no session dimension here.",
  },
]

const hrefs = computed(() => sessionTabHrefs(props.sessionId, props.returnTo))
const chips = computed(() => (props.session ? sessionHeaderChips(props.session) : []))
const initial = computed(() => (props.agentName ?? "Agent").slice(0, 1).toUpperCase())

const verdict = computed(() => {
  const session = props.session
  if (!session) return "Reading the session record…"
  const turns = `${formatGovernNumber(session.turn_count)} ${session.turn_count === 1 ? "turn" : "turns"}`
  return `Status ${session.status} · ${turns} · fence ${formatGovernNumber(session.evidence_fence_version)}`
})

const copyState = ref<"idle" | "copied">("idle")
let copyTimer: ReturnType<typeof setTimeout> | null = null

async function copyLink(): Promise<void> {
  if (!import.meta.client) return
  try {
    await navigator.clipboard?.writeText(window.location.href)
    copyState.value = "copied"
  } catch {
    // A browser that refuses clipboard access leaves the button idle; the URL is
    // in the address bar either way, so no error is invented.
    copyState.value = "idle"
  }
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    copyState.value = "idle"
  }, 2_000)
}

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})

const tabs = computed(() =>
  SESSION_TABS.map((tab) => ({
    id: tab.id,
    label: tab.label,
    count: tab.id === "memories" && props.memoryCount !== null ? String(props.memoryCount) : undefined,
    // The memories badge counts a proposed contract, so its accessible name says
    // so: a screen reader must not read it as a served count.
    ariaLabel:
      tab.id === "memories" && props.memoryCount !== null
        ? `${tab.label}, ${props.memoryCount} from the proposed memory contract`
        : tab.label,
  })),
)
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <template v-if="loading">
      <div class="flex flex-col gap-2" aria-hidden="true">
        <div class="h-4 w-40 motion-safe:animate-pulse rounded bg-raised" />
        <div class="h-7 w-[36rem] max-w-full motion-safe:animate-pulse rounded-md bg-raised" />
        <div class="h-5 w-[28rem] max-w-full motion-safe:animate-pulse rounded-md bg-raised" />
      </div>
      <div class="h-[38px] border-b border-line" aria-hidden="true" />
      <div class="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_470px]" aria-hidden="true">
        <div class="flex flex-col gap-3 rounded-[10px] border border-line bg-surface p-4">
          <div class="h-4 w-40 motion-safe:animate-pulse rounded bg-raised" />
          <div class="h-24 motion-safe:animate-pulse rounded-lg bg-raised" />
          <div class="h-24 motion-safe:animate-pulse rounded-lg bg-raised" />
        </div>
        <div class="flex flex-col gap-3 rounded-[10px] border border-line bg-surface p-4">
          <div class="h-4 w-32 motion-safe:animate-pulse rounded bg-raised" />
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
          <div class="h-6 motion-safe:animate-pulse rounded bg-raised" />
        </div>
      </div>
    </template>

    <template v-else>
      <ConsolePageHeader
        :title="title"
        state="live"
        :verdict="verdict"
        contract="operator.sessions.read.v1"
        scope="Organization"
        range="Session record"
        :coverage="session ? `${session.turns.length} turn records on this read` : ''"
        :observed="session?.updated_at ?? null"
        :notes="HEADER_NOTES"
      >
        <template #back>
          <div class="mb-1 flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-3">
            <NuxtLink
              :to="returnTo"
              class="inline-flex items-center gap-1.5 rounded-sm text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              ← Back to Sessions
            </NuxtLink>
            <IxChip dashed :title="`${SESSION_POSITION_REASON} (${SESSION_POSITION_SOURCE})`">
              position not exposed
            </IxChip>
          </div>
        </template>

        <div v-if="session" class="flex flex-wrap items-center gap-2">
          <LiveSessionStatusPill :status="session.status" />
          <span class="inline-flex items-center gap-1.5 text-xs text-fg-2">
            <span
              class="inline-flex size-5 shrink-0 items-center justify-center rounded-md bg-accent-tint font-mono text-[0.625rem] font-semibold text-info-ink"
              aria-hidden="true"
            >{{ initial }}</span>
            <NuxtLink
              :to="`/agents/${encodeURIComponent(session.agent_id)}`"
              class="truncate rounded-sm hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              {{ agentName ?? session.agent_id }}
            </NuxtLink>
          </span>

          <IxChip dashed title="The user id is not in operator.sessions.read.v1">user not exposed</IxChip>

          <IxChip v-for="chip in chips" :key="chip.key" :mono="chip.mono" :title="chip.title">
            {{ chip.value }}
          </IxChip>
        </div>

        <template #actions>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            disabled
            :title="SESSION_NEIGHBOUR_REASON"
          >
            Prev <kbd class="font-mono text-[0.6875rem] text-fg-3">[</kbd>
          </button>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            disabled
            :title="SESSION_NEIGHBOUR_REASON"
          >
            Next <kbd class="font-mono text-[0.6875rem] text-fg-3">]</kbd>
          </button>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            @click="copyLink"
          >
            <Link2 v-if="copyState === 'idle'" :size="13" :stroke-width="1.9" aria-hidden="true" />
            <Copy v-else :size="13" :stroke-width="1.9" aria-hidden="true" />
            {{ copyState === "copied" ? "Copied" : "Copy link" }}
          </button>
        </template>
      </ConsolePageHeader>

      <SessionTabs :tabs="tabs" :hrefs="hrefs" :active="tab" />

      <p class="sr-only" aria-live="polite">
        {{ copyState === "copied" ? "Link copied to the clipboard" : "" }}
      </p>

      <slot />
    </template>
  </div>
</template>
