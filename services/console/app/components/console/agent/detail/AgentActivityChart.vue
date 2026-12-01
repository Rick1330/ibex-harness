<script setup lang="ts">
import { computed } from "vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import { useProposedAgentActivity, proposedActivityForRecord, axisTicks, positionPercent } from "@/lib/agent-content"
import { useAgentDetail } from "@/lib/agent-detail"
import { formatGovernClock, formatGovernNumber } from "@/lib/govern-format"

/**
 * `Sessions and errors` (boards 26 and 27).
 *
 * A stacked column per bucket: sessions that completed (accent) and the errored
 * share (crit). Directive and configuration changes are vertical markers with
 * their label, so a step in the shape can be read against a change.
 *
 * The chart is drawn from the proposed activity contract, so the caller renders
 * the "Proposed contract" chip; this component only states what it drew in its
 * accessible name. Nothing animates, so reduced motion needs no special case.
 *
 * That contract names one agent. The series prop comes from the seam, not from
 * the agent, so the chart checks the slug it describes against the agent on
 * screen and draws nothing when they differ: a sample series must never be read
 * as this agent's traffic.
 */
const props = withDefaults(
  defineProps<{
    sessions: number[]
    errors: number[]
    from: string
    bucketMinutes: number
    annotations?: { at: string; label: string; kind: "directive" | "config" }[]
    /** Required text summary; the chart has no other accessible name. */
    label: string
    height?: number
  }>(),
  { annotations: () => [], height: 150 },
)

const read = useAgentDetail()
const proposed = useProposedAgentActivity()
const series = computed(() => proposedActivityForRecord(proposed.data, read.agent?.slug ?? null))

const count = computed(() => props.sessions.length)
const to = computed(() => {
  const start = Date.parse(props.from)
  if (!Number.isFinite(start)) return props.from
  return new Date(start + Math.max(1, count.value) * props.bucketMinutes * 60_000).toISOString()
})
const peak = computed(() => Math.max(1, ...props.sessions))
const total = computed(() => props.sessions.reduce((sum, value) => sum + value, 0))
const totalErrors = computed(() => props.errors.reduce((sum, value) => sum + value, 0))
const ticks = computed(() => axisTicks(props.from, to.value, 5))

const summary = computed(
  () =>
    `${props.label}: ${count.value} buckets of ${props.bucketMinutes} minutes, ${formatGovernNumber(total.value)} sessions, ${formatGovernNumber(totalErrors.value)} errored, peak ${formatGovernNumber(peak.value)}.` +
    (props.annotations.length > 0
      ? ` Changes: ${props.annotations.map((entry) => `${entry.label} at ${formatGovernClock(entry.at)}`).join("; ")}.`
      : ""),
)

function okHeight(sessions: number, errors: number): string {
  return `${Math.max(0, ((sessions - Math.min(errors, sessions)) / peak.value) * 100)}%`
}

function errorHeight(sessions: number, errors: number): string {
  return `${Math.max(0, (Math.min(errors, sessions) / peak.value) * 100)}%`
}
</script>

<template>
  <div v-if="series" class="flex min-w-0 flex-col gap-2">
    <div class="relative min-w-0" :style="{ height: `${height}px` }" role="img" :aria-label="summary">
      <div class="flex h-full min-w-0 items-end gap-px">
        <span
          v-for="(value, index) in sessions"
          :key="index"
          class="flex h-full min-w-0 flex-1 flex-col justify-end"
          aria-hidden="true"
        >
          <span class="w-full bg-crit/70" :style="{ height: errorHeight(value, errors[index] ?? 0) }" />
          <span class="w-full bg-viz-1/60" :style="{ height: okHeight(value, errors[index] ?? 0) }" />
        </span>
      </div>

      <span
        v-for="annotation in annotations"
        :key="annotation.label"
        class="pointer-events-none absolute inset-y-0 border-l border-dashed border-line-strong"
        :style="{ left: `${positionPercent(annotation.at, from, to)}%` }"
        aria-hidden="true"
      >
        <span class="absolute top-0 left-1 rounded border border-dashed border-line-strong bg-surface px-1 font-mono text-[0.625rem] leading-4 whitespace-nowrap text-fg-3">
          {{ annotation.label }}
        </span>
      </span>
    </div>

    <div class="flex min-w-0 justify-between font-mono text-[0.625rem] leading-4 text-fg-3" aria-hidden="true">
      <span v-for="tick in ticks" :key="tick">{{ formatGovernClock(tick).replace(" UTC", "") }}</span>
    </div>
  </div>

  <IxNotExposed v-else :label="label" reason="not in this contract" source="agent.activity.v1" />
</template>
