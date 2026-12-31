<script setup lang="ts">
import { computed } from "vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxWaterfall from "@/components/ix/IxWaterfall.vue"
import { formatDuration } from "@/lib/format"
import {
  EXPLORE_TRACE_DETAIL_CONTRACT,
  RUN_SPAN_KINDS,
  runSpanKind,
  runWaterfall,
} from "@/lib/explore-view"
import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"

/**
 * "Waterfall" (board 13).
 *
 * The bars are the span rows the detail payload returned, placed on the run's own
 * axis: an offset is `started_at − run.started_at` and a width is
 * `ended_at − started_at`. A span with no end is counted and named, never drawn as
 * a zero-width bar.
 *
 * `operation_kind` is a free-form string, so the legend's five kinds are a display
 * mapping (one hue, one meaning) and each row keeps the verbatim name.
 */
const props = defineProps<{ detail: PublicOperatorTraceDetail }>()

const waterfall = computed(() => runWaterfall(props.detail))
const spansAvailable = computed(
  () => !props.detail.unavailable_sections.some((section) => section === "spans") && props.detail.spans.length > 0,
)

const kindsPresent = computed(() => {
  const present = new Set(props.detail.spans.map((span) => runSpanKind(span.operation_kind)))
  return RUN_SPAN_KINDS.filter((entry) => present.has(entry.kind))
})

const modelShare = computed(() => {
  const llm = waterfall.value.spans.filter((span) => span.kind === "llm")
  if (llm.length === 0) return null
  const longest = Math.max(...llm.map((span) => span.duration))
  return waterfall.value.total === 0 ? null : longest / waterfall.value.total
})

const sub = computed(() => {
  if (!spansAvailable.value) return "no span rows were returned"
  const share = modelShare.value
  const text = share === null ? "" : `proportional to time · ${(share * 100).toFixed(1)}% of the axis is one model call`
  return text || "proportional to time"
})

const axis = computed(() => {
  const total = waterfall.value.total
  return [0, 0.25, 0.5, 0.75, 1].map((fraction) => formatDuration(Math.round(total * fraction)))
})
</script>

<template>
  <IxPanel title="Waterfall" :sub="sub" flush>
    <template #actions>
      <ul class="flex flex-wrap items-center justify-end gap-3 text-xs text-fg-2" aria-label="Span kinds">
        <li v-for="kind in kindsPresent" :key="kind.kind" class="flex items-center gap-1.5">
          <span class="size-[7px] rounded-full" :style="{ background: kind.colour }" aria-hidden="true" />
          {{ kind.label }}
        </li>
        <li v-if="waterfall.errorCount > 0" class="flex items-center gap-1.5">
          <span class="size-[7px] rounded-full" style="background: var(--ix-crit)" aria-hidden="true" />
          error
        </li>
      </ul>
    </template>

    <div v-if="spansAvailable" class="px-4 py-3">
      <div
        class="ix-scroll flex min-w-0 flex-col gap-2 overflow-x-auto"
        tabindex="0"
        role="region"
        aria-label="Span timings waterfall, scrollable"
      >
        <div class="flex min-w-[48rem] flex-col gap-2">
      <div class="flex items-center gap-2 pl-[13.5rem] pr-[4.5rem]" aria-hidden="true">
        <span
          v-for="(label, index) in axis"
          :key="`${index}-${label}`"
          class="flex-1 font-mono text-[0.625rem] text-fg-3"
          :class="index === 0 ? 'text-left' : index === axis.length - 1 ? 'text-right' : 'text-center'"
        >
          {{ label }}
        </span>
      </div>
      <IxWaterfall :spans="waterfall.spans" label="Span timings on the run's own axis" :total="waterfall.total" />
        </div>
      </div>
    </div>

    <div v-else class="p-4">
      <IxNotExposed
        label="Span timings"
        :reason="
          props.detail.unavailable_sections.includes('spans')
            ? 'the contract marks spans unavailable for this run'
            : 'the run returned no span rows'
        "
        :source="EXPLORE_TRACE_DETAIL_CONTRACT"
      />
    </div>
  </IxPanel>
</template>
