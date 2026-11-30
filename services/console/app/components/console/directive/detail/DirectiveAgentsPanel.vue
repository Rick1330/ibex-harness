<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { affectedAgents } from "@/lib/directive-detail"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * "Agents using this directive" (board 32, right column).
 *
 * The served contract binds a directive to exactly one agent, so the honest
 * answer is one row — not a joined list. The note says why the panel cannot grow.
 */
const props = defineProps<{ detail: PublicOperatorDirectiveDetail; returnTo: string }>()

const rows = computed(() => affectedAgents(props.detail))
</script>

<template>
  <IxPanel title="Agents using this directive" :sub="`${rows.length} agent`">
    <ul class="flex flex-col">
      <li v-for="row in rows" :key="row.key" class="flex items-center gap-2 py-1">
        <span
          class="flex size-5 shrink-0 items-center justify-center rounded-md border border-line-subtle bg-raised font-mono text-[0.625rem] font-semibold text-fg-2"
          aria-hidden="true"
        >
          {{ row.name.slice(0, 1).toUpperCase() }}
        </span>
        <NuxtLink
          :to="`/agents/${encodeURIComponent(row.id)}?return=${encodeURIComponent(returnTo)}`"
          class="ix-link inline-flex min-w-0 items-center gap-1 text-xs text-fg-1"
        >
          <span class="truncate">{{ row.name }}</span>
          <ArrowUpRight :size="11" :stroke-width="2" aria-hidden="true" />
        </NuxtLink>
        <span class="ml-auto shrink-0 font-mono text-[0.75rem] tabular-nums text-fg-2">{{ row.sessionsLabel }}</span>
      </li>
    </ul>
    <p class="mt-2 border-t border-line-subtle pt-2 text-[0.6875rem] leading-4 text-fg-3">
      A directive belongs to one agent in this contract, so this panel cannot list more. A shared directive needs a
      separate contract.
    </p>
    <p class="mt-1">
      <IxSourceLabel source="operator.directives.get.v1 · agent_id" />
    </p>
  </IxPanel>
</template>
