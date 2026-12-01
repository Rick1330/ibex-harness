<script setup lang="ts">
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { PlatformTrend } from "@/lib/platform-view"

/**
 * The board's three trend panels (board 38), which the contract cannot fill.
 *
 * Each panel keeps the board's title and the one current value the snapshot
 * carries, then marks the missing series with one dashed row. No series is drawn
 * and no sampled line is substituted.
 */
defineProps<{ trends: PlatformTrend[] }>()
</script>

<template>
  <div class="grid min-w-0 gap-3 lg:grid-cols-3">
    <IxPanel v-for="trend in trends" :key="trend.id" :title="trend.title" :sub="trend.sub">
      <IxNotExposed label="Series" :reason="trend.reason" :source="trend.source" />
    </IxPanel>
  </div>
</template>
