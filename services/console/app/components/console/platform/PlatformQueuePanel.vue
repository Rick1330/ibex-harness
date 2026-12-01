<script setup lang="ts">
import IxKv from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { PlatformKvItem } from "@/lib/platform-view"

/**
 * The ingestion and outbox readout behind the page's second tab: four snapshot
 * fields as label/value rows, in the panel the board draws every readout in.
 */
defineProps<{ items: PlatformKvItem[] }>()
</script>

<template>
  <IxPanel title="Ingestion and outbox">
    <IxKv :items="items" />
  </IxPanel>
</template>
