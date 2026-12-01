<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import type { AnalyticsHourPoint } from "@/lib/analytics-content"
import { ANALYTICS_TOKEN_Y_TICKS, ANALYTICS_X_TICKS, tokensChartLabel } from "@/lib/analytics-detail"

/**
 * "Tokens over time" (board 44): one bar per hour, input and output stacked, the
 * board's five gridlines and its six-hour x labels. The board's second segment is
 * drawn in the error hue; it carries the output series named in the legend, so it
 * uses that series' colour instead of a status colour that would mean "error".
 */
const props = defineProps<{ hours: AnalyticsHourPoint[] }>()

const max = ANALYTICS_TOKEN_Y_TICKS[0]?.value ?? 1
const label = computed(() => tokensChartLabel(props.hours))

function height(value: number): string {
  return `${Math.min(100, Math.max(0, (value / max) * 100))}%`
}

function top(value: number): string {
  return `${((max - value) / max) * 100}%`
}
</script>

<template>
  <IxPanel title="Tokens over time" sub="by agent">
    <template #actions>
      <span class="flex items-center gap-4 text-xs text-fg-2">
        <span class="inline-flex items-center gap-1.5">
          <span class="size-2 rounded-full bg-viz-1" aria-hidden="true" />
          input
        </span>
        <span class="inline-flex items-center gap-1.5">
          <span class="size-2 rounded-full bg-viz-2" aria-hidden="true" />
          output
        </span>
      </span>
    </template>

    <figure class="flex min-w-0 flex-col gap-2">
      <div class="flex min-w-0 gap-2">
        <div class="relative h-[220px] w-[4.25rem] shrink-0 font-mono text-[0.71875rem] text-fg-3" aria-hidden="true">
          <span
            v-for="tick in ANALYTICS_TOKEN_Y_TICKS"
            :key="tick.value"
            class="absolute right-1 -translate-y-1/2"
            :style="{ top: top(tick.value) }"
          >{{ tick.label }}</span>
        </div>
        <div class="relative h-[220px] min-w-0 flex-1">
          <span
            v-for="tick in ANALYTICS_TOKEN_Y_TICKS"
            :key="`grid-${tick.value}`"
            class="absolute inset-x-0 border-t border-line-subtle"
            :style="{ top: top(tick.value) }"
            aria-hidden="true"
          />
          <div class="absolute inset-0 flex items-end gap-[2px]" role="img" :aria-label="label">
            <span
              v-for="(point, index) in hours"
              :key="index"
              class="flex h-full min-w-0 flex-1 flex-col justify-end"
              aria-hidden="true"
            >
              <span class="w-full rounded-t-[1px] bg-viz-2" :style="{ height: height(point.outputTokensM) }" />
              <span class="w-full rounded-t-[1px] bg-viz-1 opacity-80" :style="{ height: height(point.inputTokensM) }" />
            </span>
          </div>
        </div>
      </div>
      <div class="flex justify-between pr-0 pl-[4.75rem] font-mono text-[0.71875rem] text-fg-3" aria-hidden="true">
        <span v-for="(tick, index) in ANALYTICS_X_TICKS" :key="`${tick}-${index}`">{{ tick }}</span>
      </div>
    </figure>
  </IxPanel>
</template>
