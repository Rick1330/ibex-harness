<script setup lang="ts">
import { onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import AgentListView from "@/components/console/agent/list/AgentListView.vue"
import {
  agentListViewString,
  parseAgentListState,
  serializeAgentListState,
  type AgentListState,
} from "@/lib/agent-view"

/**
 * Agents: the URL is the state (spec §7, plan §2).
 *
 * Two layers round-trip through `app/lib/agent-view`:
 *
 * - the request fields the API accepts (`search`, `status`, `tags`, `cursor`,
 *   `limit`), so an existing link keeps narrowing the read and the codec stays the
 *   same;
 * - the presentation fields (`group`, `view`), which reorder and label the rows
 *   that were read.
 *
 * A URL this page can reproduce is left exactly as it arrived. A URL it cannot
 * reproduce is rewritten to the state it was read as, so the address bar never
 * claims a filter the list is not applying.
 */
const route = useRoute()
const router = useRouter()

const state = ref<AgentListState>(stateFromQuery(route.query))
const returnTo = ref(route.fullPath)

useHead({ title: "Agents · IBEX Console" })

function strictStateFromQuery(query: Record<string, unknown>): AgentListState | null {
  try {
    return parseAgentListState(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): AgentListState {
  return strictStateFromQuery(query) ?? parseAgentListState(query, false)
}

function rewrite(next: AgentListState): void {
  void router
    .replace({ query: Object.fromEntries(serializeAgentListState(next)) })
    .then(() => {
      returnTo.value = route.fullPath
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
    if (current && agentListViewString(next) === agentListViewString(current)) {
      returnTo.value = route.fullPath
      return
    }
    rewrite(next)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (route.path !== "/agents") return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseAgentListState(route.query, false)
    // Assigning a fresh object also fires the state watcher, which finishes the
    // normalisation. Returning early on an equal parse would leave a URL that
    // still claims a field the read ignores.
    if (strict && agentListViewString(parsed) === agentListViewString(state.value)) {
      returnTo.value = route.fullPath
      return
    }
    state.value = parsed
    returnTo.value = route.fullPath
  },
)
</script>

<template>
  <AgentListView :state="state" :return-to="returnTo" @update="state = $event" />
</template>
