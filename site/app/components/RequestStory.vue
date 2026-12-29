<script setup lang="ts">
import { requiredSample } from "../../shared/samples";
import { shallowRef } from "#imports";
const examples = [
  {
    step: "Conversation",
    title: "Can you send it to my office instead?",
    body: "The customer wants to reroute order #48213. Support Concierge needs an address from an earlier exchange.",
    url: "session-conversation/7c3f9e21",
    action: "Read the conversation",
    meta: "Session 7c3f9e21",
    rows: [
      ["Agent", "Support Concierge"],
      ["Tool", "reroute_parcel"],
      ["Turn", "2 of 4"],
    ],
  },
  {
    step: "Memory",
    title: "Office address is 14 Pine St, Floor 3",
    body: "The previous address on Harbor Road is marked superseded. Follow the active record back to the exchange that supplied it.",
    url: "memory-lineage/2b70d9e3",
    action: "Inspect the address history",
    meta: "Memory 2b70d9e3",
    rows: [
      ["Category", "Factual"],
      ["Confidence", "0.88"],
      ["Source", "b3158f6c · T2"],
    ],
  },
  {
    step: "Evidence",
    title: "All four turns were captured.",
    body: "Check what the sample retained. For governed sessions with evidence configured, IBEX attempts a best-effort outbox write after the response.",
    url: "session-evidence/7c3f9e21",
    action: "Check the capture",
    meta: "Capture 7c3f9e21",
    rows: [
      ["Capture", "Complete"],
      ["Turns", "4 of 4"],
      ["Fence", "6"],
    ],
  },
];
const current = shallowRef(requiredSample(examples[0]));
</script>
<template>
  <section class="story">
    <div>
      <small>02 / Inspect</small>
      <h2>Follow the delivery.</h2>
      <p>
        Follow order #48213 from a customer’s question to the memory that
        changed the delivery.
      </p>
      <button
        v-for="(example, index) in examples"
        :key="example.step"
        :aria-pressed="current === example"
        @mouseenter="current = example"
        @focus="current = example"
        @click="current = example"
      >
        0{{ index + 1 }} &nbsp; {{ example.step }} <span>→</span>
      </button>
    </div>
    <div class="example">
      <div class="plot-title">
        <b>IBEX Console</b><span>Illustrative demo · sample data</span>
      </div>
      <div :key="current.step" class="scene">
        <small>{{ current.meta }}</small>
        <h3>{{ current.title }}</h3>
        <p>{{ current.body }}</p>
        <div v-if="current.step === 'Conversation'" class="slice">
          <div class="slice-head">
            <b>Turn 2</b> <code>11:46:09 · 1.3 s</code>
          </div>
          <div><b>↓ Recall</b> 3 memories packed · 41 ms</div>
          <div><code>reroute_parcel</code> → confirmed</div>
          <div>
            <b>Support Concierge</b> Done. I’ve rerouted it to 14 Pine St, Floor
            3.
          </div>
        </div>
        <div v-else-if="current.step === 'Memory'" class="slice">
          <div class="slice-head">
            <b>Recall candidates</b><code>Score</code>
          </div>
          <div class="candidate">
            <b>✓ 14 Pine St, Floor 3</b><code>0.91</code>
          </div>
          <div class="candidate">
            <s>9 Harbor Rd · superseded</s><code>0.58</code>
          </div>
          <div>Threshold 0.60 · Only the current address was packed.</div>
        </div>
        <div v-else class="slice">
          <div class="slice-head"><b>Turn capture</b><code>Fence 6</code></div>
          <div
            v-for="(event, i) in [
              'Order located',
              'Parcel rerouted',
              'Refund preference saved',
              'Conversation closed',
            ]"
            :key="event"
            class="candidate"
          >
            <b>T{{ i + 1 }} · {{ event }}</b
            ><code>✓</code>
          </div>
        </div>
        <div class="facts">
          <div v-for="pair in current.rows" :key="pair[0]">
            {{ pair[0] }}<b>{{ pair[1] }}</b>
          </div>
        </div>
        <a :href="'/demo/#' + current.url">{{ current.action }} →</a>
      </div>
    </div>
  </section>
</template>

<style scoped>
.marketing .example {
  padding: clamp(16px, 2vw, 28px);
  align-self: start;
}
.marketing .example h3 {
  font-size: clamp(24px, 2.1vw, 34px);
  margin: 12px 0;
}
.marketing .example p {
  font-size: 15px;
  margin: 0 0 18px;
}
.slice {
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--paper);
  overflow: hidden;
  font-size: 14px;
}
.slice > div {
  padding: 9px 13px;
  border-top: 1px solid var(--line);
}
.slice .slice-head,
.candidate {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.slice .slice-head {
  border: 0;
  background: var(--panel);
}
.slice b {
  margin-right: 6px;
  font-weight: 570;
}
.slice code,
.slice s {
  font-size: 13px;
  color: var(--muted);
}
@media (prefers-reduced-motion: no-preference) {
  .scene {
    animation: enter 0.26s ease-out backwards;
  }
  .slice > div {
    animation: enter 0.32s ease-out backwards;
  }
  .slice > div:nth-child(2) {
    animation-delay: 0.08s;
  }
  .slice > div:nth-child(3) {
    animation-delay: 0.16s;
  }
  .slice > div:nth-child(n + 4) {
    animation-delay: 0.24s;
  }
  @keyframes enter {
    from {
      opacity: 0;
      transform: translateY(7px);
    }
  }
}
</style>
