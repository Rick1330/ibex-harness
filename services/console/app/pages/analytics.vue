<script setup lang="ts">
import { ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import AnalyticsView from "@/components/console/analytics/AnalyticsView.vue"
import { parseAnalyticsQuery, serializeAnalyticsQuery, type AnalyticsListState } from "@/lib/govern-query"
import { parsePreviewState } from "@/lib/preview-state"

const route = useRoute()
const router = useRouter()

/**
 * The page, not the shared codec, chooses the first view: the board opens on the
 * 30-day window grouped by agent, while `ANALYTICS_LIST_DEFAULT` (shared with the
 * policy, audit and platform pages in `govern-query.ts`) is 14 days grouped by
 * provider. Only an absent parameter is overridden, so a shared link keeps exactly
 * what it names and the codec's URL contract is unchanged.
 */
function initialState(query: Record<string, unknown>): AnalyticsListState {
  const parsed = parseAnalyticsQuery(query)
  const has = (name: string): boolean => query[name] !== undefined && query[name] !== ""
  return {
    ...parsed,
    range: has("range") ? parsed.range : "30d",
    dimension: has("dimension") ? parsed.dimension : "agent",
  }
}

const state = ref<AnalyticsListState>(initialState(route.query))

useHead({ title: "Analytics · IBEX Console" })

function serialized(value: AnalyticsListState): string {
  return serializeAnalyticsQuery(value).toString()
}

watch(
  state,
  (next) => {
    if (!import.meta.client) return
    if (serialized(next) === serialized(initialState(route.query))) return
    void router.replace({ query: Object.fromEntries(serializeAnalyticsQuery(next)) }).catch(() => undefined)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (route.path !== "/analytics") return
    const parsed = initialState(route.query)
    if (serialized(parsed) === serialized(state.value)) return
    state.value = parsed
  },
)
</script>

<template>
  <AnalyticsView :state="state" :preview-state="parsePreviewState(route.query.state)" @update="state = $event" />
</template>
