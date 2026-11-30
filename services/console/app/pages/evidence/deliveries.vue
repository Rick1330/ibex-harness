<script setup lang="ts">
import { onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import EvidenceDeliveriesView from "@/components/console/evidence/deliveries/DeliveriesView.vue"
import {
  deliveriesViewQueryString,
  parseDeliveriesView,
  serializeDeliveriesView,
  type DeliveriesViewState,
} from "@/lib/evidence-deliveries"

/**
 * Deliveries (plan D7): the real route for what used to be `?tab=delivery`.
 *
 * `/evidence?tab=delivery` redirects here and keeps the window, so both
 * representations resolve. The window, the state filter and the local text
 * filter live in the URL; none of them is sent upstream except `range`, because
 * the summary contract accepts nothing else.
 */
const route = useRoute()
const router = useRouter()

const state = ref<DeliveriesViewState>(stateFromQuery(route.query))

useHead({ title: "Deliveries · IBEX Console" })

function strictStateFromQuery(query: Record<string, unknown>): DeliveriesViewState | null {
  try {
    return parseDeliveriesView(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): DeliveriesViewState {
  return strictStateFromQuery(query) ?? parseDeliveriesView(query, false)
}

function serialized(value: DeliveriesViewState): string {
  return deliveriesViewQueryString(value)
}

function rewrite(value: DeliveriesViewState): void {
  void router.replace({ query: Object.fromEntries(serializeDeliveriesView(value)) }).catch(() => undefined)
}

onMounted(() => {
  if (!strictStateFromQuery(route.query)) rewrite(state.value)
})

watch(
  state,
  (next) => {
    if (!import.meta.client) return
    const current = strictStateFromQuery(route.query)
    if (current && serialized(next) === serialized(current)) return
    rewrite(next)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (route.path !== "/evidence/deliveries") return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseDeliveriesView(route.query, false)
    if (strict && serialized(parsed) === serialized(state.value)) return
    state.value = parsed
  },
)
</script>

<template>
  <EvidenceDeliveriesView :state="state" @update="state = $event" />
</template>
