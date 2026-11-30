<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue"
import { Copy, Link2 } from "@lucide/vue"
import ConsolePageHeader from "@/components/console/ConsolePageHeader.vue"
import IxChip from "@/components/ix/IxChip.vue"
import AgentAvatar from "@/components/console/agent/list/AgentAvatar.vue"
import AgentStatusPill from "@/components/console/agent/AgentStatusPill.vue"
import AgentTabsRow from "./AgentTabsRow.vue"
import type { AgentTabId } from "@/lib/agent-detail"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import { shortId } from "@/lib/session-list"
import type { OperatorAgent } from "~~/shared/operator/contracts"

/**
 * The agent detail shell (boards 26–30).
 *
 * One entity header, one tab row, one slot for the routed tab. The header is the
 * same on every tab; only the `h1` never changes (it is the agent's name), and the
 * tab row marks the route the reader is on.
 *
 * The header carries the identity the live contract returns — name, status, slug,
 * full id, provider · model, tags — and the About disclosure keeps the contract,
 * the scope and the limitations reachable. Two board affordances cannot be
 * honoured: the list position and `Prev`/`Next` need an ordering and neighbours
 * `operator.agents.read.v1` does not return, so both render disabled with the
 * reason attached rather than as dead links.
 */
const props = defineProps<{
  agent: OperatorAgent | null
  returnTo: string
  tab: AgentTabId
  loading: boolean
}>()

const HEADER_NOTES = [
  {
    lead: "What this contract does not carry.",
    body: "Health, budget, environment, owner, and drift are not part of this contract and are not shown.",
  },
  {
    lead: "Where the 24-hour figures and charts come from.",
    body: "Sessions, error rate, p95 latency and the charts render a proposed agent.activity.v1 contract. They are marked proposed wherever they appear, and the tab says when the fixture describes a different agent.",
  },
  {
    lead: "What the tabs read.",
    body: "Sessions and Memories are the live organization reads narrowed to this agent id. Directive versions and usage come from operator.directives.read.v1; the directive text and the configuration are proposed contracts with no served route.",
  },
]

const POSITION_REASON = "position in the list is not in this contract"
const NEIGHBOUR_REASON = "neighbouring agents are not in this contract"

const backLabel = computed(() => (props.returnTo.startsWith("/sessions") ? "Back to sessions" : "Back to agents"))
const activeTab = computed<AgentTabId>(() => props.tab)

const verdict = computed(() => {
  const agent = props.agent
  if (!agent) return "Reading the agent record…"
  return `Status ${agent.status} · ${agent.slug} · updated ${formatGovernStamp(agent.updated_at)}`
})

const providerLabel = computed(() => {
  const agent = props.agent
  if (!agent?.default_provider) return "Provider not set"
  return agent.default_model ? `${agent.default_provider} · ${agent.default_model}` : agent.default_provider
})

const copyState = ref<"idle" | "copied" | "failed">("idle")
let copyTimer: ReturnType<typeof setTimeout> | null = null

async function copy(kind: "id" | "link"): Promise<void> {
  if (!import.meta.client) return
  const value = kind === "id" ? props.agent?.id : window.location.href
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    copyState.value = "copied"
  } catch {
    copyState.value = "failed"
  }
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    copyState.value = "idle"
  }, 2_000)
}

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <template v-if="loading">
      <div class="flex flex-col gap-2" aria-hidden="true">
        <div class="h-4 w-40 motion-safe:animate-pulse rounded bg-raised" />
        <div class="h-12 w-[28rem] max-w-full motion-safe:animate-pulse rounded-md bg-raised" />
        <div class="h-5 w-[34rem] max-w-full motion-safe:animate-pulse rounded-md bg-raised" />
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

    <template v-else-if="agent">
      <ConsolePageHeader
        :title="agent.name"
        state="live"
        :verdict="verdict"
        contract="operator.agents.read.v1"
        scope="Organization"
        range="Agent record"
        :coverage="`${formatGovernNumber(agent.total_sessions)} sessions · ${formatGovernNumber(agent.total_memories)} memories on the live counters`"
        :observed="agent.updated_at"
        :notes="HEADER_NOTES"
      >
        <template #back>
          <div class="mb-1 flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-3">
            <NuxtLink
              :to="returnTo"
              class="inline-flex items-center gap-1.5 rounded-sm text-fg-3 hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              ← {{ backLabel }}
            </NuxtLink>
            <IxChip dashed :title="POSITION_REASON">position not exposed</IxChip>
          </div>
        </template>

        <div class="flex min-w-0 flex-col gap-3">
          <div class="flex min-w-0 flex-wrap items-start gap-3">
            <AgentAvatar :name="agent.name" :size="48" />
            <div class="flex min-w-0 flex-col gap-1.5">
              <div class="flex flex-wrap items-center gap-2">
                <AgentStatusPill :status="agent.status" />
                <IxChip mono :title="`Slug`">{{ agent.slug }}</IxChip>
                <IxChip :title="`Provider and model`">{{ providerLabel }}</IxChip>
                <IxChip v-for="tag in agent.tags" :key="tag" :title="`Tag`">{{ tag }}</IxChip>
              </div>
            </div>
          </div>

          <dl class="flex min-w-0 flex-wrap items-center gap-x-6 gap-y-1 font-mono text-[0.6875rem] text-fg-3">
            <div class="flex min-w-0 items-center gap-2">
              <dt class="uppercase tracking-[0.06em]">Agent ID</dt>
              <dd class="truncate text-fg-2" :title="agent.id">{{ agent.id }}</dd>
            </div>
            <div class="flex items-center gap-2">
              <dt class="uppercase tracking-[0.06em]">Short</dt>
              <dd>{{ shortId(agent.id) }}</dd>
            </div>
            <div class="flex items-center gap-2">
              <dt class="uppercase tracking-[0.06em]">Created</dt>
              <dd>{{ formatGovernStamp(agent.created_at) }}</dd>
            </div>
            <div class="flex items-center gap-2">
              <dt class="uppercase tracking-[0.06em]">Updated</dt>
              <dd>{{ formatGovernStamp(agent.updated_at) }}</dd>
            </div>
          </dl>
        </div>

        <template #actions>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            disabled
            :title="NEIGHBOUR_REASON"
          >
            Prev <kbd class="font-mono text-[0.6875rem] text-fg-3">[</kbd>
          </button>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            disabled
            :title="NEIGHBOUR_REASON"
          >
            Next <kbd class="font-mono text-[0.6875rem] text-fg-3">]</kbd>
          </button>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            :aria-label="copyState === 'copied' ? 'Agent ID copied' : 'Copy agent ID'"
            @click="copy('id')"
          >
            <Copy :size="13" :stroke-width="1.9" aria-hidden="true" />
            {{ copyState === "copied" ? "Copied" : "Copy agent ID" }}
          </button>
          <button
            type="button"
            class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
            @click="copy('link')"
          >
            <Link2 :size="13" :stroke-width="1.9" aria-hidden="true" />
            Copy link
          </button>
        </template>
      </ConsolePageHeader>

      <AgentTabsRow :agent="agent" :return-to="returnTo" :tab="activeTab" />

      <p class="sr-only" aria-live="polite">
        {{ copyState === "copied" ? "Copied to the clipboard" : "" }}
      </p>

      <slot />
    </template>
  </div>
</template>
