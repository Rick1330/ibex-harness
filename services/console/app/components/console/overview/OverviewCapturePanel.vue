<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernNumber } from "@/lib/govern-format"
import type { OverviewCaptureBand } from "@/lib/overview-view"

/**
 * "Capture completeness" (board 11).
 *
 * A six-band share of the runs this page read, with the contract codes folded
 * into the "other" band named on hover. The share is of the page, not of the
 * organization: the list contract reports no window total, so a window share
 * would be an invented denominator.
 */
const props = defineProps<{ bands: OverviewCaptureBand[]; total: number }>()

const present = computed(() => props.bands.filter((band) => band.count > 0))
const sub = computed(() =>
  props.total === 0 ? "no run rows read" : `${formatGovernNumber(props.total)} runs read · this page`,
)
</script>

<template>
  <IxPanel title="Capture completeness" :sub="sub">
    <div v-if="total > 0" class="flex flex-col gap-3">
      <div class="flex h-2.5 overflow-hidden rounded-sm" role="img" :aria-label="`Capture completeness of ${total} runs read: ${present.map((band) => `${band.count} ${band.label}`).join(', ')}`">
        <span
          v-for="band in present"
          :key="band.id"
          class="block h-full"
          :style="{ width: `${band.share}%`, background: band.colour }"
        />
      </div>
      <ul class="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-fg-2">
        <li v-for="band in bands" :key="band.id" class="flex items-center gap-1.5">
          <span class="size-[7px] rounded-full" :style="{ background: band.colour }" aria-hidden="true" />
          <span>{{ band.label }}</span>
          <span class="font-mono text-fg-3">{{ formatGovernNumber(band.count) }}</span>
          <span
            v-if="band.codes.length > 1 && band.count > 0"
            class="font-mono text-[0.625rem] text-fg-3"
            :title="band.codes.join(' · ')"
          >
            +{{ band.codes.slice(0, -1).join(" · ") }}
          </span>
        </li>
      </ul>
      <p class="text-[0.6875rem] leading-4 text-fg-3">
        Share of the runs this page read. The window share is not served, so no other denominator is used.
      </p>
    </div>
    <p v-else class="text-xs leading-5 text-fg-3">
      No run rows were read, so no capture share is computed. An empty page is not a page of complete captures.
    </p>
  </IxPanel>
</template>
