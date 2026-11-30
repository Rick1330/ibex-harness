<script setup lang="ts">
import SessionConversationView from "@/components/console/session/detail/SessionConversationView.vue"

/**
 * `/sessions/:id` — the Conversation tab (board 15).
 *
 * The default child of the session shell. It reads the session and the proposed
 * contracts through the same composables the shell uses, so the SSR payload holds
 * one copy of each read and no second request is issued.
 */
</script>

<template>
  <SessionConversationView />
</template>
