<script setup lang="ts">
import AgentDirectiveView from "@/components/console/agent/detail/AgentDirectiveView.vue"

/**
 * `/agents/:id/directive` — the Directive tab (board 29).
 *
 * The tab has no query state of its own: versions and usage are a seven-day live
 * read, and the proposed text/diff is one fixture. The page is a route so the tab
 * can be linked, reloaded and bookmarked.
 */
useHead({ title: "Directive · Agent · IBEX Console" })
</script>

<template>
  <AgentDirectiveView />
</template>
