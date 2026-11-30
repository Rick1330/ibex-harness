<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import EvidenceSkeleton from "@/components/console/evidence/EvidenceSkeleton.vue"
import { formatGovernClock } from "@/lib/govern-format"
import { PROPOSED_COMPLETENESS_CONTRACT } from "@/lib/evidence-content"
import type { CompletenessBand } from "@/lib/evidence-view"

/**
 * "Capture completeness over time" (board 34).
 *
 * No served contract carries a bucketed completeness series, so this panel
 * renders the proposed contract and says so. It plots *shares*, not counts: two
 * counts per bucket would make the y-axis mean two different things, and the
 * board's own axis is a percentage.
 *
 * The chart carries its own text alternative. Colour is not the only signal: the
 * legend names both series and the summary states the range each one covered.
 */
const props = defineProps<{ bands: CompletenessBand[]; loading: boolean }>()

const GEOMETRY = { width: 640, height: 184, left: 46, right: 630, top: 10, bottom: 152 } as const

function xFor(index: number): number {
  const span = Math.max(1, props.bands.length - 1)
  return GEOMETRY.left + (index / span) * (GEOMETRY.right - GEOMETRY.left)
}

function yFor(share: number): number {
  return GEOMETRY.bottom - share * (GEOMETRY.bottom - GEOMETRY.top)
}

function line(shareOf: (band: CompletenessBand) => number): string {
  return props.bands.map((band, index) => `${xFor(index).toFixed(1)},${yFor(shareOf(band)).toFixed(1)}`).join(" L")
}

const completeLine = computed(() => line((band) => band.completeShare))
const partialLine = computed(() => line((band) => band.partialShare))

const ticks = computed(() =>
  [1, 0.75, 0.5, 0.25, 0].map((share) => ({
    share,
    y: Number(yFor(share).toFixed(1)),
    label: `${Math.round(share * 100)}%`,
  })),
)

const timeLabels = computed(() => {
  if (props.bands.length === 0) return []
  const indexes = [...new Set([0, Math.floor((props.bands.length - 1) / 2), props.bands.length - 1])]
  return indexes.map((index, position) => ({
    x: Number(xFor(index).toFixed(1)),
    text: formatGovernClock(props.bands[index]!.at),
    // The first and last labels sit on the plot edge, so anchor them inward
    // rather than letting half the glyph fall outside the viewBox.
    anchor: position === 0 ? "start" : position === indexes.length - 1 ? "end" : "middle",
  }))
})

const summary = computed(() => {
  if (props.bands.length === 0) return "No bucket was returned, so no share is plotted."
  const complete = props.bands.map((band) => band.completeShare)
  const partial = props.bands.map((band) => band.partialShare)
  const low = Math.round(Math.min(...complete) * 100)
  const high = Math.round(Math.max(...complete) * 100)
  const peak = Math.round(Math.max(...partial) * 100)
  return `Complete-capture share stayed between ${low}% and ${high}% across ${props.bands.length} buckets; the partial share peaked at ${peak}%.`
})
</script>

<template>
  <IxPanel title="Capture completeness over time" sub="share of the runs each bucket counts, per 15 min">
    <template #actions>
      <IxProposedChip :subject="PROPOSED_COMPLETENESS_CONTRACT" />
    </template>

    <EvidenceSkeleton v-if="loading" :rows="5" height="1.75rem" label="Reading the completeness series" />
    <div v-else-if="bands.length" class="flex flex-col gap-2">
      <svg
        :viewBox="`0 0 ${GEOMETRY.width} ${GEOMETRY.height}`"
        class="w-full"
        role="img"
        :aria-label="summary"
        preserveAspectRatio="none"
      >
        <line
          v-for="tick in ticks"
          :key="tick.label"
          :x1="GEOMETRY.left"
          :x2="GEOMETRY.right"
          :y1="tick.y"
          :y2="tick.y"
          stroke="var(--ix-line-subtle)"
        />
        <text
          v-for="tick in ticks"
          :key="`label-${tick.label}`"
          :x="GEOMETRY.left - 6"
          :y="tick.y + 3"
          text-anchor="end"
          class="ix-chart-label"
        >
          {{ tick.label }}
        </text>
        <path :d="`M${completeLine}`" fill="none" stroke="var(--ix-accent)" stroke-width="1.6" />
        <path :d="`M${partialLine}`" fill="none" stroke="var(--ix-warn)" stroke-width="1.6" />
        <text
          v-for="label in timeLabels"
          :key="`time-${label.x}`"
          :x="label.x"
          :y="GEOMETRY.bottom + 16"
          :text-anchor="label.anchor"
          class="ix-chart-label"
        >
          {{ label.text }}
        </text>
      </svg>
      <div class="flex flex-wrap items-center gap-4 text-xs text-fg-2">
        <span class="flex items-center gap-1.5"><span class="ix-legend-dot ix-legend-dot-complete" aria-hidden="true" />complete</span>
        <span class="flex items-center gap-1.5"><span class="ix-legend-dot ix-legend-dot-partial" aria-hidden="true" />partial</span>
        <span class="text-fg-3">y-axis: share of the bucket · x-axis: bucket start (UTC)</span>
      </div>
    </div>
    <p v-else class="py-6 text-sm text-fg-3">
      The proposed series returned no bucket. Nothing is interpolated across the gap.
    </p>
  </IxPanel>
</template>

<style scoped>
.ix-chart-label {
  font-family: var(--font-mono);
  font-size: 10.5px;
  fill: var(--ix-fg-3);
}

.ix-legend-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.ix-legend-dot-complete {
  background: var(--ix-accent);
}

.ix-legend-dot-partial {
  background: var(--ix-warn);
}
</style>
