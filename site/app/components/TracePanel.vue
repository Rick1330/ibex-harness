<script setup lang="ts">
import { requiredSample } from "../data/samples";
import type { Ref } from "vue";
import { inject, shallowRef } from "#imports";
import type { OperatorTraceDetailResponse } from "../../../services/console/shared/operator/generated/types.gen";
import { related, link, title, type Sample } from "../data/console";
const { row } = defineProps<{ row: Sample }>();
const snapshot = requiredSample(
  inject<Ref<{ traces: OperatorTraceDetailResponse[] }>>("demoSnapshot"),
);
const trace = requiredSample(
  snapshot.value.traces.find((t) => t.trace_id === row.id),
);
const start = Date.parse(trace.started_at);
const duration = requiredSample(trace.duration_ms);
const stages = trace.spans.map((s) => ({
  ...s,
  offset: Date.parse(s.started_at) - start,
  ms: Date.parse(requiredSample(s.ended_at)) - Date.parse(s.started_at),
}));
const selected = shallowRef(
  stages.find((s) => s.error_code) || requiredSample(stages.at(0)),
);
const agent = requiredSample(related("agents", row.fields.Agent).at(0));
const notes: Record<string, string> = {
  "Directive resolution":
    row.fields.Agent + " loaded directive " + agent.fields["Dir."] + ".",
  "Context assembly": row.fields.Recall + " memories returned for ranking.",
  "Model call": trace.error_code
    ? "The model timed out before a response arrived."
    : row.fields.Model + " returned its response.",
  "Evidence delivery": "Capture is " + trace.evidence.completeness + ".",
};
</script>
<template>
  <div class="summary-grid">
    <div
      v-for="[name, value, note] in [
        ['Duration', row.fields.Duration, trace.status],
        ['Recall', row.fields.Recall, 'candidates'],
        ['Tools', row.fields.Tools, 'calls'],
        ['Capture', trace.evidence.completeness, trace.evidence.capture_mode],
        ['Delivery', trace.evidence.publication_state, 'evidence'],
      ]"
      :key="name"
    >
      <small>{{ name }}</small
      ><strong>{{ value }}</strong
      ><small>{{ note }}</small>
    </div>
  </div>
  <div class="split">
    <div class="stack">
      <article>
        <h2>Trace waterfall</h2>
        <p>{{ trace.request_id }} · {{ row.fields.At }} UTC</p>
        <div class="ruler">
          <span>0 ms</span><span>{{ duration / 2 }} ms</span
          ><span>{{ duration }} ms</span>
        </div>
        <button
          v-for="s in stages"
          :key="s.span_id"
          class="span-row"
          :class="{ chosen: selected === s }"
          :aria-pressed="selected === s"
          @focus="selected = s"
          @click="selected = s"
          @mouseenter="selected = s"
        >
          <span
            >{{ s.operation_kind }}<small>{{ s.status }}</small></span
          >
          <span class="span-track"
            ><i
              :class="{ failed: s.error_code }"
              :style="{
                marginLeft: (s.offset / duration) * 100 + '%',
                width: (s.ms / duration) * 100 + '%',
              }" /></span
          ><code>{{ s.ms }} ms</code>
        </button>
      </article>
      <article>
        <h2>Evidence and delivery</h2>
        <FieldList
          :fields="{
            Capture: trace.evidence.completeness,
            Publication: trace.evidence.publication_state,
            Watermark: trace.evidence.source_watermark,
            Freshness: trace.evidence.freshness,
          }"
        />
        <a v-if="trace.error_code" href="#session-evidence/5e1a7c39"
          >Inspect the failed delivery →</a
        >
        <a v-else href="#evidence">Inspect evidence stores →</a>
      </article>
    </div>
    <article class="inspector">
      <small>Span · {{ selected.span_id }}</small>
      <h2>{{ selected.operation_kind }}</h2>
      <p>{{ notes[selected.operation_kind] }}</p>
      <FieldList
        :fields="{
          Offset: '+' + selected.offset + ' ms',
          Duration: selected.ms + ' ms',
          'Share of run': ((selected.ms / duration) * 100).toFixed(2) + '%',
          Status: selected.error_code || selected.status,
          Model: row.fields.Model!,
        }"
      />
      <a
        v-if="trace.session_id"
        class="related-link"
        href="#session-conversation/5e1a7c39/turn-4"
        >Open the SAVE20 conversation · Turn 4 →</a
      >
      <a class="related-link" :href="link('agents', agent)"
        >{{ title(agent) }} →</a
      >
      <h3>Other runs for this agent</h3>
      <a
        v-for="t in related('explore', row.fields.Agent)
          .filter((t) => t.id !== row.id)
          .slice(0, 3)"
        :key="t.id"
        class="related-link"
        :href="link('explore', t)"
        >{{ t.id }} · {{ t.fields.Duration }} · {{ t.fields.At }}</a
      >
    </article>
  </div>
</template>
<style scoped>
.console .span-row,
.ruler {
  display: grid;
  width: 100%;
  grid-template-columns: minmax(90px, 25%) 1fr 78px;
  align-items: center;
  gap: 10px;
  padding: 13px 8px;
  text-align: left;
  border: 0;
  border-radius: 0;
  border-top: var(--rule);
  font-size: 13px;
}
.ruler {
  display: flex;
  justify-content: space-between;
  color: var(--sub);
  font-size: 11px;
}
.span-row small {
  display: block;
}
.span-track {
  background: var(--ix-overlay);
  overflow: hidden;
  border-radius: 3px;
}
.span-track i {
  display: block;
  min-width: 3px;
  height: 10px;
  background: var(--ix-fg-2);
}
.span-track i.failed {
  background: var(--ix-crit);
}
.span-row code {
  text-align: right;
}
</style>
