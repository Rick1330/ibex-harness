<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import DirectiveDetailView from "@/components/console/directive/detail/DirectiveDetailView.vue"
import { directiveTabFromQuery, isDirectiveTab, type DirectiveTabId } from "@/lib/directive-detail"
import { safeDirectiveReturn } from "@/lib/return-to"
import {
  defaultLiveDirectiveDetailQuery,
  serializeLiveDirectiveDetailQuery,
  type LiveDirectiveDetailQuery,
} from "~~/shared/operator/directive-query"

/**
 * The directive detail route.
 *
 * Board 32 has no tab row, so the detail is one page. The frozen browser suite
 * pins five tabs and a `tab=` parameter, so the tabs stay as view state on this
 * one route rather than becoming child routes: a child route per tab would move
 * the same panels behind URLs the suite does not drive, and there is no board
 * that asks for them.
 *
 * The URL carries `range` (the usage window the API accepts), `tab` (which panel
 * is open) and `return` (where "Back to directives" goes). Anything else is
 * dropped on mount, so a stale link narrows to a state this page can reproduce.
 */
const route = useRoute()
const router = useRouter()

const directiveId = computed(() => String(route.params.directiveId ?? ""))
const returnTo = computed(() => safeDirectiveReturn(route.query.return))

const state = ref<LiveDirectiveDetailQuery>(stateFromQuery())
const tab = ref<DirectiveTabId>(directiveTabFromQuery(route.query))

/**
 * One builder for every URL rewrite on this page.
 *
 * `return` is part of the location, not of the view state: dropping it on a tab
 * or range change would send "Back to directives" to an unfiltered first page.
 */
function buildQuery(nextState: LiveDirectiveDetailQuery, nextTab: DirectiveTabId, back: unknown): Record<string, string> {
  const query: Record<string, string> = Object.fromEntries(serializeLiveDirectiveDetailQuery(nextState))
  if (nextTab !== "versions") query.tab = nextTab
  if (typeof back === "string" && back) query.return = back
  return query
}

function acceptable(query: Record<string, unknown>): boolean {
  const keys = Object.keys(query)
  if (keys.some((key) => !["range", "tab", "return"].includes(key))) return false
  const range = typeof query.range === "string" ? query.range : "7d"
  if (!["24h", "7d", "30d"].includes(range)) return false
  const nextTab = typeof query.tab === "string" ? query.tab : "versions"
  return isDirectiveTab(nextTab)
}

function stateFromQuery(): LiveDirectiveDetailQuery {
  const range = route.query.range
  const candidate = typeof range === "string" ? range : undefined
  const query: LiveDirectiveDetailQuery =
    candidate === "24h" || candidate === "7d" || candidate === "30d"
      ? { range: candidate }
      : defaultLiveDirectiveDetailQuery()
  return query
}

function rewrite(): void {
  void router.replace({ query: buildQuery(state.value, tab.value, route.query.return) }).catch(() => undefined)
}

onMounted(() => {
  if (!acceptable(route.query)) rewrite()
})

watch(
  () => route.query,
  () => {
    if (!route.path.startsWith("/directives/")) return
    state.value = stateFromQuery()
    tab.value = directiveTabFromQuery(route.query)
  },
)

watch([state, tab], () => {
  if (!import.meta.client) return
  const target = buildQuery(state.value, tab.value, route.query.return)
  if (JSON.stringify(target) === JSON.stringify(buildQuery(stateFromQuery(), directiveTabFromQuery(route.query), route.query.return))) {
    return
  }
  rewrite()
})

useHead(() => ({ title: "Directive · IBEX Console" }))
</script>

<template>
  <DirectiveDetailView
    v-model:tab="tab"
    :directive-id="directiveId"
    :state="state"
    :return-to="returnTo"
    @update="state = $event"
  />
</template>
