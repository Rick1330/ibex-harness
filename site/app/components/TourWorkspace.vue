<script setup lang="ts">
import { computed } from "#imports";
import type { OperatorTraceDetailResponse } from "../../../services/console/shared/operator/generated/types.gen";
import { orderTurns, timings } from "../data/order";
import { requiredSample } from "../data/samples";
const { screen, sample } = defineProps<{
  screen: string;
  sample: {
    session: { Conversation: string; Agent: string; Latency: string };
    memory: { Memory: string; Confidence: string };
    agent: {
      Agent: string;
      Model: string;
      Memories: string;
      "Sessions, 24 h": string;
    };
    traces: OperatorTraceDetailResponse[];
  };
}>();
const { agent, session, memory, traces } = sample;
const turns = orderTurns(session.Conversation);
const trace = requiredSample(traces.find((t) => t.trace_id === "c41d09aa"));
const duration = requiredSample(trace.duration_ms);
const spans = trace.spans.map((span) => ({
  name: span.operation_kind,
  ms: Date.parse(requiredSample(span.ended_at)) - Date.parse(span.started_at),
  offset: Date.parse(span.started_at) - Date.parse(trace.started_at),
  result: span.error_code || span.status,
}));
const lineage = [
  ["Source turn", "7c3f9e21 · T3", requiredSample(turns.at(2))[0]],
  ["Saved preference", "8e2c4a1f", memory.Memory],
  [
    "Recalled",
    "90d4c1b8 · T1",
    "The preference was packed into the request for order #47790 with a relevance score of 0.82.",
  ],
];
const policy = [
  ["Refunds", "Always confirm the order number before any refund."],
  [
    "Payment method",
    "Refund to the original payment method unless the customer asks otherwise.",
  ],
  ["Escalation", "Escalate chargebacks over $500 to a human reviewer."],
];
const selected = defineModel<number>({ required: true });
const turn = computed(() => requiredSample(turns.at(selected.value)));
const timing = computed(() => requiredSample(timings.at(selected.value)));
const run = computed(() => requiredSample(traces.at(selected.value)));
const stage = computed(() => requiredSample(spans.at(selected.value)));
const conversation = screen === "session-conversation";
const timeline = screen === "session-timeline";
const titles = new Map([
  ["session-conversation", "Order #48213"],
  ["session-timeline", "Turn duration"],
  ["memory-lineage", "Refund preference"],
  ["agent-detail", agent.Agent],
  ["run-detail", "Checkout · " + trace.trace_id],
  ["evidence", "Run captures"],
]);
</script>
<template>
  <div class="workspace" :data-screen="screen">
    <div class="bar">
      <strong>{{ titles.get(screen) }}</strong>
      <span>{{
        conversation || timeline ? session.Agent : "Helio Commerce"
      }}</span>
    </div>
    <div class="body">
      <template v-if="conversation || timeline">
        <div :class="conversation ? 'strip' : 'rows'">
          <button
            v-for="(item, i) in turns"
            :key="i"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            Turn {{ i + 1 }}
            <span v-if="timeline" class="rail"
              ><i
                :style="{
                  width: (Number.parseFloat(item[3] || '0') / 1.4) * 100 + '%',
                }"
            /></span>
            <span v-if="timeline">{{ item[3] }}</span>
          </button>
        </div>
        <div v-if="conversation" class="transcript">
          <div>
            <b>Customer</b><span>{{ timing.time }} UTC</span>
          </div>
          <p>{{ turn[0] }}</p>
          <div v-if="selected === 1" class="recall">
            <b>Recalled memory</b> Office address is 14 Pine St, Floor 3
            <span>0.91 relevance</span>
          </div>
          <div class="operation">{{ timing.operation }}</div>
          <template v-if="turn[1]"
            ><b>{{ agent.Agent }}</b>
            <p>{{ turn[1] }}</p></template
          >
        </div>
        <div class="inspect">
          <b>{{ timeline ? timing.operation : "Context used" }}</b>
          <span
            >{{ turn[4] }} memories · {{ timing.query }} ms recall ·
            {{ timing.packed }} / 4,096 tokens</span
          >
          <span v-if="timeline"
            >{{ timing.input }} input tokens · {{ timing.output }} output
            tokens</span
          >
          <div class="rail">
            <i :style="{ width: (timing.packed / 4096) * 100 + '%' }" />
          </div>
        </div>
      </template>
      <template v-else-if="screen === 'memory-lineage'">
        <div class="rows lineage">
          <button
            v-for="(item, i) in lineage"
            :key="i"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            <i />{{ item[0] }}<span>{{ item[1] }}</span>
          </button>
        </div>
        <div class="inspect">
          <b
            >{{ lineage.at(selected)?.[0] }} · Confidence
            {{ memory.Confidence }}</b
          >
          <p>{{ lineage.at(selected)?.[2] }}</p>
        </div>
      </template>
      <template v-else-if="screen === 'agent-detail'">
        <div class="stats">
          <span
            >Model<b>{{ agent.Model }}</b></span
          ><span
            >Sessions · 24 h<b>{{ agent["Sessions, 24 h"] }}</b></span
          ><span
            >Memories<b>{{ agent.Memories }}</b></span
          >
        </div>
        <b>Directive v4 · System first</b>
        <div class="strip">
          <button
            v-for="(rule, i) in policy"
            :key="i"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            {{ rule[0] }}
          </button>
        </div>
        <div class="inspect">
          <b>{{ policy.at(selected)?.[0] }}</b>
          <p>{{ policy.at(selected)?.[1] }}</p>
        </div>
      </template>
      <template v-else-if="screen === 'run-detail'">
        <div class="rows">
          <button
            v-for="(span, i) in spans"
            :key="span.name"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            {{ span.name }}
            <span class="rail"
              ><i
                :style="{
                  marginLeft: (span.offset / duration) * 100 + '%',
                  width: (span.ms / duration) * 100 + '%',
                }"
            /></span>
            <span>{{ span.ms.toLocaleString("en-US") }} ms</span>
          </button>
        </div>
        <div class="inspect">
          <b>{{ stage.name }} · {{ stage.result }}</b>
          <p>
            {{
              stage.result === "model_timeout"
                ? "The provider returned no reply before the 30-second deadline."
                : "Completed before the provider call began."
            }}
          </p>
        </div>
      </template>
      <template v-else>
        <div class="rows">
          <button
            v-for="(item, i) in traces"
            :key="item.trace_id"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            {{ item.trace_id }}<span>{{ item.evidence.completeness }}</span
            ><span>{{ item.evidence.publication_state }}</span>
          </button>
        </div>
        <div class="inspect">
          <b>{{ run.request_id }} · {{ run.evidence.capture_mode }}</b>
          <p>
            {{ run.evidence.source }} · {{ run.evidence.ingestion_lag_ms }} ms
            lag
          </p>
        </div>
      </template>
    </div>
  </div>
</template>
<style scoped>
.workspace {
  --pad: clamp(18px, 2vw, 34px);
  font-size: clamp(16px, 1.05vw, 20px);
  line-height: 1.48;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow-wrap: anywhere;
  box-shadow:
    0 12px 36px #0000000a,
    0 3px 6px #00000008;
  min-width: 0;
}
.bar,
.transcript > div:first-child,
.stats,
.rows button,
.strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.8em;
}
.bar {
  padding: 1em var(--pad);
  border-bottom: 1px solid var(--line);
}
.bar strong {
  font-size: 1.23em;
  font-weight: 580;
  letter-spacing: -0.035em;
}
.workspace span {
  color: var(--muted);
  font-size: max(14px, 0.9em);
  font-variant-numeric: tabular-nums;
}
.body,
.inspect,
.rows {
  display: grid;
  gap: 1em;
}
.body {
  padding: var(--pad);
  min-height: clamp(385px, 29vw, 525px);
  align-content: space-between;
}
.workspace b {
  font-weight: 570;
}
.workspace p {
  margin: 0.28em 0 0;
  font: inherit;
  color: var(--ink);
  max-width: 65ch;
}
.strip {
  gap: 5px;
  background: var(--paper);
  padding: 5px;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.workspace button {
  font-size: inherit;
  border-radius: 6px;
  min-height: 44px;
  padding: 8px;
  font-weight: 510;
}
.strip button {
  flex: 1;
  text-align: center;
}
.workspace button:hover {
  background: color-mix(in srgb, var(--ink) 9%, transparent);
}
.strip button[aria-pressed="true"] {
  color: var(--paper);
  background: var(--ink);
}
.recall {
  margin-top: 1em;
  padding-left: 1em;
  border-left: 2px solid var(--muted);
}
.recall b,
.recall span {
  display: block;
}
.operation,
.inspect {
  background: var(--paper);
  padding: 0.9em 1em;
  border: 1px solid var(--line);
  border-radius: 8px;
}
.operation {
  margin: 1em 0;
  font:
    max(15px, 0.88em)/1.55 "Geist Mono Variable",
    monospace;
}
.inspect {
  gap: 0.35em;
}
.rail {
  display: block;
  flex: 1;
  height: 7px;
  background: var(--line);
  border-radius: 3px;
}
.rail i {
  display: block;
  height: 100%;
  min-width: 3px;
  background: var(--ink);
  border-radius: 3px;
}
.body:has(> .rows) {
  grid-template-rows: 1fr auto;
}
@media (min-width: 700px) {
  [data-screen="run-detail"] .rows button {
    display: grid;
    grid-template-columns: 10em 1fr 6em;
  }
  [data-screen="run-detail"] .rows button span:last-child {
    text-align: right;
  }
}
.rows {
  gap: 0.32em;
}
.rows button {
  padding: 0.85em;
  border: 1px solid transparent;
  text-align: left;
}
.rows button[aria-pressed="true"] {
  border-color: var(--line);
  background: var(--paper);
  box-shadow: inset 3px 0 var(--ink);
}
.lineage i {
  background: none;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid currentColor;
}
.lineage button[aria-pressed="true"] i {
  background: currentColor;
}
.lineage span {
  margin-left: auto;
}
.stats b {
  display: block;
  font-size: 1.5em;
  color: var(--ink);
  letter-spacing: -0.04em;
}
@media (max-height: 1000px) and (min-width: 901px) {
  .workspace {
    --pad: 18px;
    font-size: 16px;
  }
  .body {
    min-height: 410px;
    gap: 12px;
  }
  .recall b,
  .recall span {
    display: inline;
    margin-right: 8px;
  }
  .recall span {
    margin-left: 8px;
  }
}
@media (min-height: 1080px) and (min-width: 1500px) {
  .body {
    min-height: 580px;
  }
  .rows {
    gap: 1em;
  }
}
@media (max-width: 650px) {
  .workspace {
    --pad: 14px;
  }
  .bar,
  .stats {
    flex-wrap: wrap;
    gap: 5px;
  }
  .strip {
    flex-wrap: wrap;
  }
  .strip button {
    padding: 5px;
    font-size: 14px;
  }
  .rows button {
    gap: 6px;
    padding: 9px 5px;
    flex-wrap: wrap;
    font-size: 15px;
  }
  .stats b {
    font-size: 1.2em;
  }
  .body {
    min-height: 0;
  }
}
</style>
