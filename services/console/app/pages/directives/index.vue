<script setup lang="ts">
import { onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import DirectiveListView from "@/components/console/directive/list/DirectiveListView.vue"
import {
  directivesViewQueryString,
  parseDirectivesView,
  serializeDirectivesView,
  type DirectivesViewState,
} from "@/lib/directive-view"

/**
 * Directives: the URL is the state (spec §7, plan §2).
 *
 * Two layers round-trip through `app/lib/directive-view`:
 *
 * - the request fields the API accepts (`state`, `agent_id`, `cursor`, `limit`),
 *   through the frozen `shared/operator/directive-query` codec, so an existing
 *   link keeps filtering the read byte for byte;
 * - the query language (`q`, `range`, `from`, `to`, `sort`, `group`, `view`), so a
 *   copied URL reproduces the filters, the ordering and the grouping.
 *
 * A URL this page can reproduce is left as it arrived. One it cannot reproduce is
 * rewritten to the state it was read as, so the address bar never claims a filter
 * the list is not applying.
 */
const route = useRoute()
const router = useRouter()

const state = ref<DirectivesViewState>(stateFromQuery(route.query))
const returnTo = ref(route.fullPath)

useHead({ title: "Directives · IBEX Console" })

function strictStateFromQuery(query: Record<string, unknown>): DirectivesViewState | null {
  try {
    return parseDirectivesView(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): DirectivesViewState {
  return strictStateFromQuery(query) ?? parseDirectivesView(query, false)
}

function serialized(value: DirectivesViewState): string {
  return directivesViewQueryString(value)
}

function rewrite(next: DirectivesViewState): void {
  void router
    .replace({ query: Object.fromEntries(serializeDirectivesView(next)) })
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
    if (route.path !== "/directives") return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseDirectivesView(route.query, false)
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
  <DirectiveListView :state="state" :return-to="returnTo" @update="state = $event" />
</template>
