<script setup lang="ts">
import { TrendingUp } from "@lucide/vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { PlatformTrend } from "@/lib/platform-view"

/**
 * The board's three trend panels (board 38), which the contract cannot fill.
 *
 * Each panel keeps the board's title and the one current value the snapshot
 * carries, then states exactly what a chart needs and which contract would carry
 * it. No series is drawn and no sampled line is substituted.
 */
defineProps<{ trends: PlatformTrend[] }>()
</script>

<template>
  <div class="grid min-w-0 gap-3 lg:grid-cols-3">
    <IxPanel v-for="trend in trends" :key="trend.id" :title="trend.title" :sub="trend.sub">
      <template #icon>
        <TrendingUp :size="14" :stroke-width="1.75" class="text-fg-3" aria-hidden="true" />
      </template>
      <IxNotExposed label="Series" :reason="trend.reason" :source="trend.source" />
    </IxPanel>
  </div>
</template>
