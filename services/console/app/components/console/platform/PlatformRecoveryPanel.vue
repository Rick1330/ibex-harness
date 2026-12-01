<script setup lang="ts">
import IxKv from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { PlatformKvItem } from "@/lib/platform-view"

/**
 * Recovery evidence (board 38's Recovery panel): last backup, retention, restore
 * drill and deploy, each one a field the snapshot returned. A null is "Not
 * recorded" — nothing is carried over from an earlier read.
 */
defineProps<{ items: PlatformKvItem[] }>()
</script>

<template>
  <IxPanel title="Recovery">
    <IxKv :items="items" label="Recovery" />
  </IxPanel>
</template>
