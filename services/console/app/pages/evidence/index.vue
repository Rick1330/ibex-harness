<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import EvidenceView from "@/components/console/evidence/EvidenceView.vue"
import { focusPageTitle } from "@/lib/focus"
import {
  evidenceUnacceptableReason,
  evidenceViewQueryString,
  parseEvidenceView,
  serializeEvidenceView,
  type EvidenceViewState,
} from "@/lib/evidence-view"

/**
 * Evidence: the URL is the state (spec §7, plan D7).
 *
 * `/evidence` keeps the `tab` and `range` parameters the page has always read, so
 * every existing link keeps working, and adds the free-text filter and the saved
 * view. A URL this page can reproduce is left exactly as it arrived; one it
 * cannot is rewritten to the state it was read as, so the address bar never
 * claims a filter the page is not applying.
 *
 * `?tab=delivery` is the one presentation state that now has a route of its own:
 * it redirects to `/evidence/deliveries` and carries the window with it. The
 * tombstones and redaction tabs stay here because they are views of this page's
 * two reads, not separate records.
 */
const route = useRoute()
const router = useRouter()

const state = ref<EvidenceViewState>(stateFromQuery(route.query))

useHead({ title: "Evidence · IBEX Console" })

/**
 * D7 on the server as well as in the browser: a link to the old delivery tab
 * lands on the route that owns it, with a real 302, so a shared URL never shows
 * the coverage body for a frame before the client corrects it.
 */
if (state.value.tab === "delivery") {
  const query: Record<string, string> = { range: state.value.range }
  if (state.value.q) query.q = state.value.q
  await navigateTo({ path: "/evidence/deliveries", query }, { redirectCode: 302, replace: true })
}

function strictStateFromQuery(query: Record<string, unknown>): EvidenceViewState | null {
  try {
    return parseEvidenceView(query, true)
  } catch {
    return null
  }
}

function stateFromQuery(query: Record<string, unknown>): EvidenceViewState {
  return strictStateFromQuery(query) ?? parseEvidenceView(query, false)
}

function serialized(value: EvidenceViewState): string {
  return evidenceViewQueryString(value)
}

function queryFrom(value: EvidenceViewState): Record<string, string> {
  return Object.fromEntries(serializeEvidenceView(value))
}

/** D7: the delivery tab is a route. */
async function redirectDeliveryTab(value: EvidenceViewState, options: { focus?: boolean } = {}): Promise<void> {
  if (value.tab !== "delivery") return
  const query: Record<string, string> = { range: value.range }
  if (value.q) query.q = value.q
  await router.replace({ path: "/evidence/deliveries", query }).catch(() => undefined)
  if (!options.focus) return
  // The tab that was activated no longer exists once this route is replaced, so
  // focus would fall to `<body>`. Hand it to the destination's page title, which
  // also announces where the reader landed.
  await nextTick()
  focusPageTitle()
}

onMounted(() => {
  void redirectDeliveryTab(state.value)
  if (evidenceUnacceptableReason(route.query)) {
    void router.replace({ query: queryFrom(state.value) }).catch(() => undefined)
  }
})

watch(
  state,
  (next) => {
    if (next.tab === "delivery") {
      // A tab activation is the one path where the reader's focus is on the
      // control that this navigation removes.
      void redirectDeliveryTab(next, { focus: true })
      return
    }
    if (!import.meta.client) return
    const current = strictStateFromQuery(route.query)
    if (current && serialized(next) === serialized(current)) return
    void router.replace({ query: queryFrom(next) }).catch(() => undefined)
  },
  { deep: true },
)

watch(
  () => route.query,
  () => {
    if (route.path !== "/evidence") return
    const strict = strictStateFromQuery(route.query)
    const parsed = strict ?? parseEvidenceView(route.query, false)
    if (parsed.tab === "delivery") {
      void redirectDeliveryTab(parsed)
      return
    }
    // Assigning a fresh object also fires the state watcher, which rewrites the
    // address bar, so an ignored field cannot linger in the URL.
    if (strict && serialized(parsed) === serialized(state.value)) return
    state.value = parsed
  },
)
</script>

<template>
  <EvidenceView :state="state" @update="state = $event" />
</template>
