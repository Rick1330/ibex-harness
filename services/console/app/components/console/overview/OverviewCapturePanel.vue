<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import type { OverviewCaptureBand } from "@/lib/overview-view"

/**
 * "Capture completeness" (board 11).
 *
 * A six-band share with a dot legend carrying the count of each band, sized at
 * the board's 10px track. The share is of the rows this page read; the list
 * contract reports no window total, so the subtitle says `runs read` rather than
 * borrowing a denominator it does not have.
 */
const props = defineProps<{ bands: OverviewCaptureBand[]; total: number }>()

const present = computed(() => props.bands.filter((band) => band.count > 0))
const sub = computed(() => (props.total === 0 ? "no runs read" : `${formatGovernNumber(props.total)} runs read`))
</script>

<template>
  <IxPanel title="Capture completeness" :sub="sub">
    <div class="flex flex-col gap-3">
      <div
        class="seg"
        role="img"
        :aria-label="`Capture completeness of ${total} runs read: ${present.map((band) => `${band.count} ${band.label}`).join(', ')}`"
      >
        <span v-for="band in present" :key="band.id" :style="{ width: `${band.share}%`, background: band.colour }" />
      </div>
      <ul class="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-fg-2">
        <li v-for="band in bands" :key="band.id" class="flex items-center gap-1.5">
          <span class="size-[7px] rounded-full" :style="{ background: band.colour }" aria-hidden="true" />
          <span>{{ band.label }}</span>
          <span class="font-mono text-fg-3">{{ formatGovernNumber(band.count) }}</span>
        </li>
      </ul>
    </div>
  </IxPanel>
</template>

<style scoped>
.seg {
  display: flex;
  height: 10px;
  gap: 2px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--ix-raised);
}

.seg > span {
  display: block;
  height: 100%;
}
</style>
