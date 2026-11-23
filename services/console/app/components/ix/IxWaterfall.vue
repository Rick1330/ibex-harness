<script setup lang="ts">
import { computed } from "vue"

/**
 * `IxWaterfall`: span timing bars for a trace (spec §5, board 13).
 *
 * Rows are a list, each with a name, a duration and a start offset, so the
 * waterfall is readable as text; the bar is the visual encoding of the same
 * numbers. `kind` selects the span token: LLM (accent), retrieval (memory), tool
 * (teal), policy (warn), internal (neutral). One hue, one meaning.
 */
export type IxSpanKind = "llm" | "retrieval" | "tool" | "policy" | "internal"

export type IxWaterfallSpan = {
  id: string
  name: string
  /** Milliseconds from the start of the trace. */
  start: number
  /** Duration in milliseconds. */
  duration: number
  kind: IxSpanKind
  /** 0-based nesting depth, drawn as left padding. */
  depth?: number
  status?: "ok" | "error"
}

const props = withDefaults(
  defineProps<{
    spans: IxWaterfallSpan[]
    /** Accessible name of the list. */
    label: string
    /** Total trace duration in ms; defaults to the furthest span end. */
    total?: number
  }>(),
  { total: undefined },
)

const traceTotal = computed(() => {
  if (props.total && props.total > 0) return props.total
  const ends = props.spans.map((span) => span.start + span.duration)
  return Math.max(1, ...ends)
})

const maxEnd = computed(() => Math.max(traceTotal.value, ...props.spans.map((span) => span.start + span.duration)))

function offset(span: IxWaterfallSpan): string {
  return `${(span.start / maxEnd.value) * 100}%`
}

function width(span: IxWaterfallSpan): string {
  return `${Math.max(0.6, (span.duration / maxEnd.value) * 100)}%`
}

function formatMs(value: number): string {
  if (value >= 1000) return `${(value / 1000).toFixed(2)} s`
  return `${Math.round(value)} ms`
}

function aria(span: IxWaterfallSpan): string {
  const status = span.status === "error" ? ", error" : ""
  return `${span.name}, ${span.kind}, starts ${formatMs(span.start)}, ${formatMs(span.duration)}${status}`
}
</script>

<template>
  <ul class="ix-waterfall" :aria-label="label">
    <li
      v-for="span in spans"
      :key="span.id"
      class="ix-span-row"
      :data-kind="span.kind"
      :data-status="span.status"
      :aria-label="aria(span)"
    >
      <span class="ix-span-name" :style="{ paddingLeft: `${(span.depth ?? 0) * 12}px` }">{{ span.name }}</span>
      <span class="ix-span-track" aria-hidden="true">
        <span class="ix-span-bar" :style="{ left: offset(span), width: width(span) }" />
      </span>
      <span class="ix-span-duration">{{ formatMs(span.duration) }}</span>
    </li>
  </ul>
</template>

<style scoped>
.ix-waterfall {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
}

.ix-span-row {
  display: grid;
  grid-template-columns: minmax(0, 14rem) minmax(0, 1fr) 4.5rem;
  align-items: center;
  gap: 0.75rem;
  height: 1.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  font-size: 0.8125rem;
}

.ix-span-row:last-child {
  border-bottom: 0;
}

.ix-span-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ix-fg-2);
}

.ix-span-track {
  position: relative;
  display: block;
  height: 0.5rem;
  border-radius: 2px;
  background: var(--ix-raised);
}

.ix-span-bar {
  position: absolute;
  top: 0;
  height: 100%;
  border-radius: 2px;
  background: var(--ix-span-internal);
}

.ix-span-row[data-kind="llm"] .ix-span-bar {
  background: var(--ix-span-llm);
}

.ix-span-row[data-kind="retrieval"] .ix-span-bar {
  background: var(--ix-span-retrieval);
}

.ix-span-row[data-kind="tool"] .ix-span-bar {
  background: var(--ix-span-tool);
}

.ix-span-row[data-kind="policy"] .ix-span-bar {
  background: var(--ix-span-policy);
}

.ix-span-row[data-status="error"] .ix-span-bar {
  background: var(--ix-crit);
}

.ix-span-duration {
  text-align: right;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-3);
}
</style>
