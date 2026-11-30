<script setup lang="ts">
import { ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import ExploreView from "@/components/console/explore/ExploreView.vue"
import { exploreHref, parseExploreView, type ExploreViewState } from "@/lib/explore-view"

/**
 * Explore (board 12): the URL is the state.
 *
 * `app/lib/explore-view` owns both halves of the address bar — the request fields
 * `operator.trace-query.v1` accepts and the query language — so this page only
 * parses, writes and hands the state to the view. A URL this page cannot read is
 * passed down with its error: nothing is fetched and the reader is told which
 * field was refused.
 */
const route = useRoute()
const router = useRouter()

const parsed = parseExploreView(route.query)
const state = ref<ExploreViewState>(parsed.state)
const urlError = ref<string | null>(parsed.error)
const returnTo = ref(route.fullPath)

useHead({ title: "Explore · IBEX Console" })

function update(next: ExploreViewState): void {
  state.value = next
  if (!import.meta.client) return
  void router
    .replace(exploreHref(next))
    .then(() => {
      returnTo.value = route.fullPath
    })
    .catch(() => undefined)
}

watch(
  () => route.query,
  () => {
    if (route.path !== "/explore") return
    const next = parseExploreView(route.query)
    state.value = next.state
    urlError.value = next.error
    returnTo.value = route.fullPath
  },
)
</script>

<template>
  <ExploreView :state="state" :return-to="returnTo" :url-error="urlError" @update="update" />
</template>
