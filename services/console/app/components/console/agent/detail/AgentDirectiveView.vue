<script setup lang="ts">
import { computed } from "vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import AgentDirectiveDetail from "./AgentDirectiveDetail.vue"
import { useAgentDetail, useAgentDirectiveList } from "@/lib/agent-detail"

/**
 * `/agents/:id/directive` — the Directive tab (board 29).
 *
 * The summary comes from the live directives list filtered to this agent; the
 * detail panel mounts only when a directive exists, so an agent without one costs
 * one read and no empty id request. The proposed text, diff and outcome compare
 * name an agent of their own, and the detail panel withholds them when it is not
 * this one.
 */
const read = useAgentDetail()
const directive = useAgentDirectiveList(() => read.agentId)

const agent = computed(() => read.agent)

function refresh(): void {
  void directive.retry()
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <div v-if="directive.loading" class="grid gap-4 xl:grid-cols-2" aria-hidden="true">
      <div v-for="index in 4" :key="index" class="h-56 motion-safe:animate-pulse rounded-[10px] border border-line bg-surface" />
    </div>

    <IxVerdict
      v-else-if="directive.failed"
      tone="unavailable"
      eyebrow="Live operator read"
      title="Directive read unavailable"
      body="Showing nothing rather than old data."
    >
      <template #actions>
        <button type="button" class="ix-button-secondary" @click="refresh">Retry</button>
      </template>
    </IxVerdict>

    <IxPanel v-else-if="!directive.summary || !agent" title="Directive" sub="no published directive">
      <p class="text-sm text-fg-2">No directive published.</p>
      <div class="mt-3">
        <IxNotExposed label="Directive text" reason="no served route for instruction bodies" source="operator.directives.read.v1" />
      </div>
    </IxPanel>

    <AgentDirectiveDetail
      v-else
      :directive-id="directive.summary.id"
      :agent="agent"
    />
  </div>
</template>
