<script setup lang="ts">
import { onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import LiveSessionListView from "@/components/console/session/live/LiveSessionListView.vue"
import {
  parseSessionsView,
  serializeSessionsView,
  sessionsViewQueryString,
  type SessionsViewState,
} from "@/lib/session-view"

/**
 * Sessions: the URL is the state (spec §7, plan §2).
 *
 * Two layers round-trip through `app/lib/session-view`:
 *
 * - the request fields the API accepts (`agent_id`, `status`, `cursor`, `limit`),
 *   so an existing link keeps filtering the read and the codec stays the same;
 * - the query language (`q`, `range`, `from`, `to`, `sort`, `group`, `view`), so a
 *   copied URL reproduces the filters, the window and the grouping.
 *
 * A URL this page can reproduce is left exactly as it arrived — that is what
 * keeps `/sessions?status=completed` byte-identical through a row round-trip. A
 * URL it cannot reproduce is rewritten to the state it was read as, so the
 * address bar never claims a filter the list is not applying.
 */
const route = useRoute()
const router = useRouter()

const state = ref<SessionsViewState>(stateFromQuery(route.query))
const returnTo = ref(route.fullPath)

useHead({ title: "Sessions · IBEX Console" })

function strictStateFromQuery(query: Record<string, unknown>): SessionsViewState | null {
  try {
    return parseSessionsView(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): SessionsViewState {
  return strictStateFromQuery(query) ?? parseSessionsView(query, false)
}

function serialized(value: SessionsViewState): string {
  return sessionsViewQueryString(value)
}

function rewrite(next: SessionsViewState): void {
  void router
    .replace({ query: Object.fromEntries(serializeSessionsView(next)) })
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
    if (current && serialized(next) === serialized(current)) {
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
    if (route.path !== "/sessions") return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseSessionsView(route.query, false)
    // Assigning a fresh object also fires the state watcher, which finishes the
    // normalisation. Returning early on an equal parse would leave a URL that
    // still claims a field the read ignores.
    if (strict && serialized(parsed) === serialized(state.value)) {
      returnTo.value = route.fullPath
      return
    }
    state.value = parsed
    returnTo.value = route.fullPath
  },
)
</script>

<template>
  <LiveSessionListView :state="state" :return-to="returnTo" @update="state = $event" />
</template>
