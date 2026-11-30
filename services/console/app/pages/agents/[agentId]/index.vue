<script setup lang="ts">
import AgentBehaviorView from "@/components/console/agent/detail/AgentBehaviorView.vue"

/**
 * `/agents/:id` — the Behavior tab (board 26).
 *
 * The default child of the agent shell. It reads the agent record through the same
 * composable the shell uses, so the SSR payload holds one copy of that read.
 */
</script>

<template>
  <AgentBehaviorView />
</template>
