<script setup lang="ts">
import { onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import AgentSessionsView from "@/components/console/agent/detail/AgentSessionsView.vue"
import { agentTabQueryString, parseAgentSessionsTab, serializeAgentTabState, type AgentTabState } from "@/lib/agent-view"
import { safeAgentReturn } from "@/lib/return-to"

/**
 * `/agents/:id/sessions` — the tab owns its address bar, like the Sessions index.
 *
 * The agent is the route, not a query field: `agent_id` is rejected in the URL
 * rather than silently ignored, so the page can never claim a scope it is not
 * reading. `return` is navigation state and is preserved across every rewrite.
 */
const route = useRoute()
const router = useRouter()

const state = ref<AgentTabState>(stateFromQuery(route.query))
const returnTo = ref(safeAgentReturn(route.query.return))

useHead({ title: "Sessions · Agent · IBEX Console" })

function strictStateFromQuery(query: Record<string, unknown>): AgentTabState | null {
  try {
    return parseAgentSessionsTab(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): AgentTabState {
  return strictStateFromQuery(query) ?? parseAgentSessionsTab(query, false)
}

function rewrite(next: AgentTabState): void {
  const entries = Object.fromEntries(serializeAgentTabState(next))
  const back = safeAgentReturn(route.query.return)
  if (back !== "/agents") entries.return = back
  void router
    .replace({ query: entries })
    .then(() => {
      returnTo.value = safeAgentReturn(route.query.return)
    })
    .catch(() => undefined)
}

onMounted(() => {
  if (!strictStateFromQuery(route.query)) rewrite(state.value)
})

watch(
  state,
  (next) => {
    if (!import.meta.client) return
    const current = strictStateFromQuery(route.query)
    if (current && agentTabQueryString(next) === agentTabQueryString(current)) {
      returnTo.value = safeAgentReturn(route.query.return)
      return
    }
    rewrite(next)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (!route.path.startsWith("/agents/") || !route.path.endsWith("/sessions")) return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseAgentSessionsTab(route.query, false)
    if (strict && agentTabQueryString(parsed) === agentTabQueryString(state.value)) {
      returnTo.value = safeAgentReturn(route.query.return)
      return
    }
    state.value = parsed
    returnTo.value = safeAgentReturn(route.query.return)
  },
)
</script>

<template>
  <AgentSessionsView :state="state" :return-to="returnTo" @update="state = $event" />
</template>
