<script setup lang="ts">
import AgentConfigurationView from "@/components/console/agent/detail/AgentConfigurationView.vue"

/**
 * `/agents/:id/configuration` — the Configuration tab (board 30).
 *
 * A read-only projection: live identity, the proposed configuration contract, and
 * the effective capture mode. There is no write path anywhere in the console.
 */
useHead({ title: "Configuration · Agent · IBEX Console" })
</script>

<template>
  <AgentConfigurationView />
</template>
