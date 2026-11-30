<script setup lang="ts">
import { computed } from "vue"
import AgentTabs from "./AgentTabs.vue"
import { agentTabHrefs, agentTabLabel, AGENT_TABS, useAgentDirectiveList, type AgentTabId } from "@/lib/agent-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import type { OperatorAgent } from "~~/shared/operator/contracts"

/**
 * The tab row plus its live counts.
 *
 * Mounted only once the agent record resolved, so the directive read it needs for
 * the `vN` badge cannot run against an agent id the operator session could not
 * read. Sessions and Memories counts are the agent's own all-time counters.
 */
const props = defineProps<{ agent: OperatorAgent; returnTo: string; tab: AgentTabId }>()

const directive = useAgentDirectiveList(() => props.agent.id)
const hrefs = computed(() => agentTabHrefs(props.agent.id, props.returnTo))

const tabs = computed(() =>
  AGENT_TABS.map((tab) => {
    let count: string | undefined
    if (tab.id === "sessions") count = formatGovernNumber(props.agent.total_sessions)
    if (tab.id === "memories") count = formatGovernNumber(props.agent.total_memories)
    if (tab.id === "directive" && directive.summary?.active_version_num != null) {
      count = `v${directive.summary.active_version_num}`
    }
    return {
      id: tab.id,
      label: tab.label,
      count,
      ariaLabel:
        tab.id === "directive" && count
          ? `${agentTabLabel(tab.id, directive.summary)}, live pointer`
          : tab.label,
    }
  }),
)
</script>

<template>
  <AgentTabs :tabs="tabs" :hrefs="hrefs" :active="tab" />
</template>
