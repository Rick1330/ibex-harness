<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue"
import { Copy, Link2 } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxChip from "@/components/ix/IxChip.vue"
import MemoryTabs from "@/components/console/memory/detail/MemoryTabs.vue"
import LiveMemoryStatusPill from "./LiveMemoryStatusPill.vue"
import {
  MEMORY_NEIGHBOUR_REASON,
  MEMORY_POSITION_REASON,
  MEMORY_POSITION_SOURCE,
  MEMORY_TABS,
  memoryHeaderChips,
  memoryTabHrefs,
  type MemoryTabId,
} from "@/lib/memory-detail"
import { MEMORY_CATEGORY_LABELS } from "@/lib/memory-list"
import { formatGovernNumber } from "@/lib/govern-format"
import type { PublicOperatorMemoryDetail } from "~~/shared/operator/public"

/**
 * The memory detail shell (boards 21–24).
 *
 * One entity header, one tab row, one slot for the routed tab. The header is the
 * same on every tab; only the `h1` can change (the remembered text when the
 * proposed contract covers this memory, the record id otherwise).
 *
 * The header reuses `ConsolePageHeader` so the contract, the scope, the verdict
 * and the limitations stay reachable in the About disclosure — the same honesty
 * surface every other console page carries. The entity chips sit in its body
 * slot, and no paragraph is rendered there, which is what keeps the disclosure
 * the only prose in the header.
 *
 * Two board affordances cannot be honoured by this contract, and both say so
 * instead of pretending: the list position (`1 of 318`) and `Prev`/`Next` need an
 * ordering and a neighbour the memory read does not return. They render disabled
 * with the reason attached, not as dead links.
 */
const props = defineProps<{
  memoryId: string
  memory: PublicOperatorMemoryDetail | null
  returnTo: string
  tab: MemoryTabId
  title: string
  agentName: string | null
  /** Distinct proposed lifecycle events, or null when the fixture covers another memory. */
  historyCount: number | null
  loading: boolean
}>()

const HEADER_NOTES = [
  {
    lead: "What this contract does not carry.",
    body: "Content, embeddings, and free-form metadata are not part of this contract and are not shown.",
  },
  {
    lead: "Where the text and the event log come from.",
    body: "Remembered text, lifecycle events and the retrieval list render the proposed memory contract (v2-contracts/memory). They are labelled proposed and are never presented as this memory's capture.",
  },
  {
    lead: "Delivery and retention are not claimed.",
    body: "The read carries classification, lifecycle and counters. The write outbox, projection stores, vector presence, subject and erasure requests have no route here and are named as not exposed.",
  },
]

const hrefs = computed(() => memoryTabHrefs(props.memoryId, props.returnTo))
const chips = computed(() => (props.memory ? memoryHeaderChips(props.memory) : []))
const initial = computed(() => (props.agentName ?? "Agent").slice(0, 1).toUpperCase())

const verdict = computed(() => {
  const memory = props.memory
  if (!memory) return "Reading the memory record…"
  const retrievals = `${formatGovernNumber(memory.retrieval_count)} ${memory.retrieval_count === 1 ? "retrieval" : "retrievals"}`
  return `Status ${memory.status} · ${MEMORY_CATEGORY_LABELS[memory.category]} · ${retrievals} · revision ${formatGovernNumber(memory.lifecycle_revision)}`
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
  MEMORY_TABS.map((tab) => {
    let count: string | undefined
    if (tab.id === "history" && props.historyCount !== null) count = String(props.historyCount)
    if (tab.id === "retrievals" && props.memory) count = formatGovernNumber(props.memory.retrieval_count)
    const ariaLabel =
      tab.id === "history" && props.historyCount !== null
        ? `${tab.label}, ${props.historyCount} from the proposed memory contract`
        : tab.label
    return { id: tab.id, label: tab.label, count, ariaLabel }
  }),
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
      <div class="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]" aria-hidden="true">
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
        contract="operator.memories.read.v1"
        scope="Organization"
        range="Memory record"
        :coverage="memory ? `${formatGovernNumber(memory.retrieval_count)} recorded retrievals` : ''"
        :observed="memory?.updated_at ?? null"
        :notes="HEADER_NOTES"
      >
        <template #back>
          <div class="mb-1 flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-3">
            <NuxtLink
              :to="returnTo"
              class="inline-flex items-center gap-1.5 rounded-sm text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              ← Back to Memories
            </NuxtLink>
            <IxChip dashed :title="`${MEMORY_POSITION_REASON} (${MEMORY_POSITION_SOURCE})`">
              position not exposed
            </IxChip>
          </div>
        </template>

        <div v-if="memory" class="flex flex-wrap items-center gap-2">
          <LiveMemoryStatusPill :status="memory.status" />
          <span class="inline-flex min-w-0 items-center gap-1.5 text-xs text-fg-2">
            <span class="sr-only">Agent</span>
            <span class="flex min-w-0 items-center gap-1.5">
              <span
                class="inline-flex size-5 shrink-0 items-center justify-center rounded-md bg-accent-tint font-mono text-[0.625rem] font-semibold text-info-ink"
                aria-hidden="true"
              >{{ initial }}</span>
              <NuxtLink
                :to="`/agents/${encodeURIComponent(memory.agent_id)}`"
                class="truncate rounded-sm hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              >
                {{ agentName ?? memory.agent_id }}
              </NuxtLink>
              <span class="truncate font-mono text-[0.625rem] text-fg-3" :title="memory.agent_id">{{ memory.agent_id }}</span>
            </span>
          </span>

          <IxChip v-if="memory.pinned" dashed>pinned</IxChip>
          <IxChip v-for="chip in chips" :key="chip.key" :mono="chip.mono" :title="chip.title">
            {{ chip.value }}
          </IxChip>
        </div>

        <template #actions>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            disabled
            :title="MEMORY_NEIGHBOUR_REASON"
          >
            Prev <kbd class="font-mono text-[0.6875rem] text-fg-3">[</kbd>
          </button>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            disabled
            :title="MEMORY_NEIGHBOUR_REASON"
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

      <MemoryTabs :tabs="tabs" :hrefs="hrefs" :active="tab" />

      <p class="sr-only" aria-live="polite">
        {{ copyState === "copied" ? "Link copied to the clipboard" : "" }}
      </p>

      <slot />
    </template>
  </div>
</template>
