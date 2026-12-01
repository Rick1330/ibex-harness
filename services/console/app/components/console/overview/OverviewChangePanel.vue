<script setup lang="ts">
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"

/**
 * "What changed" (board 11, right panel).
 *
 * The board reads an ordered change feed. No contract in this console carries
 * one — the platform snapshot states the current state, and the event stream is
 * a connection indicator only — so the panel keeps the not-exposed marker and
 * stops there. A diff of two snapshots would not be a feed.
 */
</script>

<template>
  <IxPanel title="What changed" sub="newest first">
    <div class="flex min-h-[12rem] items-center">
      <IxNotExposed class="w-full" label="Change feed" source="operator.events.stream" />
    </div>
  </IxPanel>
</template>
