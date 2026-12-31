<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import { AGENT_STATUS_LABELS, agentPreviewFacts, type AgentRow } from "@/lib/agent-view"

/**
 * The Agents list preview (board 25).
 *
 * Every value is a field `operator.agents.read.v1` returned plus the live
 * directive pointer when the directives read carries one. No proposed activity
 * series, recent-session read or invented health figure is shown here.
 */
const props = defineProps<{
  row: AgentRow | null
  returnTo: string
  directiveReadFailed: boolean
}>()

const statusTone = computed<"ok" | "warn" | "crit" | "neutral">(() => {
  switch (props.row?.status) {
    case "active":
      return "ok"
    case "paused":
      return "warn"
    case "suspended":
      return "crit"
    default:
      return "neutral"
  }
})

const facts = computed(() => (props.row ? agentPreviewFacts(props.row, props.directiveReadFailed) : []))

function agentHref(row: AgentRow, tab = ""): string {
  const base = `/agents/${encodeURIComponent(row.id)}`
  return `${base}${tab}?return=${encodeURIComponent(props.returnTo)}`
}
</script>

<template>
  <div data-agent-preview class="flex min-w-0 flex-col gap-3">
    <template v-if="row">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <IxBadge :tone="statusTone">{{ AGENT_STATUS_LABELS[row.status] }}</IxBadge>
        <NuxtLink
          :to="agentHref(row)"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
        >
          Open agent
          <ArrowUpRight :size="13" :stroke-width="2" aria-hidden="true" />
        </NuxtLink>
      </div>

      <div class="min-w-0">
        <h3 class="truncate text-base leading-6 font-semibold text-fg-1" :title="row.name">{{ row.name }}</h3>
        <p class="mt-0.5 truncate font-mono text-xs text-fg-3" :title="row.slug">{{ row.slug }}</p>
      </div>

      <dl class="flex flex-col">
        <div
          v-for="fact in facts"
          :key="fact.label"
          class="flex items-baseline gap-3 border-b border-line-subtle py-1.5 last:border-0"
        >
          <dt class="w-24 shrink-0 text-xs text-fg-3">{{ fact.label }}</dt>
          <dd
            class="min-w-0 truncate text-xs text-fg-2"
            :class="{ 'font-mono tabular-nums': fact.mono }"
            :title="fact.value"
          >
            {{ fact.value }}
          </dd>
        </div>
      </dl>

      <div class="flex flex-wrap items-center gap-2 border-t border-line-subtle pt-2.5">
        <NuxtLink :to="agentHref(row, '/sessions')" class="ix-button-secondary inline-flex h-7 items-center px-2 text-xs">
          Sessions
        </NuxtLink>
        <NuxtLink :to="agentHref(row, '/memories')" class="ix-button-secondary inline-flex h-7 items-center px-2 text-xs">
          Memories
        </NuxtLink>
      </div>
    </template>

    <p v-else class="text-xs leading-5 text-fg-3">Select an agent to inspect</p>
  </div>
</template>
