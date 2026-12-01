<script setup lang="ts">
import MemoryOverviewView from "@/components/console/memory/detail/MemoryOverviewView.vue"

/**
 * `/memories/:id` — the Overview tab (board 21).
 *
 * The default child of the memory shell. It reads the memory and the proposed
 * contract through the same composables the shell uses, so the SSR payload holds
 * one copy of each read and no second request is issued.
 */
</script>

<template>
  <MemoryOverviewView />
</template>
