<script setup lang="ts">
import { requiredSample } from "../../shared/samples";
import { computed, ref } from "#imports";
import { docs } from "../data/navigation";
const memories = [
  { name: "Deployment runbook", tokens: 384, score: 96 },
  { name: "Last incident summary", tokens: 256, score: 89 },
  { name: "Release checklist", tokens: 160, score: 81 },
  { name: "Team preferences", tokens: 96, score: 62 },
];
// Enumerate the 16 possible packs for this fixed illustration.
const packs = memories
  .reduce((sets, item) => [...sets, ...sets.map((set) => [...set, item])], [
    [],
  ] as (typeof memories)[])
  .map((items) => ({
    items,
    score: items.reduce((n, m) => n + m.score, 0),
    tokens: items.reduce((n, m) => n + m.tokens, 0),
  }))
  .sort((a, b) => b.score - a.score || a.tokens - b.tokens);
const budget = ref(512);
const pack = computed(() => requiredSample(packs.find((p) => p.tokens <= budget.value)));
</script>
<template>
  <section id="context" class="assembly">
    <div>
      <small>01 / Context assembly</small>
      <h2>What fits in the<br >context window?</h2>
      <p>
        Your agent needs room for instructions, tools and a reply. IBEX uses the
        space left over for the most useful combination of memories.
      </p>
      <p class="tip">
        Move the budget slider. At 512 tokens, three short memories beat the
        highest-scoring document on its own.
      </p>
      <a :href="docs + '/context/ranking-and-packing'"
        >Read the packing algorithm ↗</a
      >
    </div>
    <div class="experiment">
      <div class="headline">
        <label for="budget">Memory budget</label
        ><output for="budget">{{ budget }} tokens</output>
      </div>
      <input
        id="budget"
        v-model.number="budget"
        type="range"
        min="96"
        max="896"
        step="16"
        :aria-valuetext="budget + ' tokens'"
      >
      <div class="columns">
        <span>Candidate</span><span>Score</span><span>Tokens</span
        ><span>Decision</span>
      </div>
      <div
        v-for="(m, i) in memories"
        :key="m.name"
        class="columns item"
        :class="{ included: pack.items.includes(m) }"
      >
        <span><i :style="{ '--n': i }" />{{ m.name }}</span
        ><span>{{ (m.score / 100).toFixed(2) }}</span
        ><span>{{ m.tokens }}</span
        ><span>{{ pack.items.includes(m) ? "Packed" : "Skipped" }}</span>
      </div>
      <div class="stack" aria-hidden="true">
        <i
          v-for="(m, i) in memories"
          :key="m.name"
          :style="{
            '--n': i,
            width: pack.items.includes(m)
              ? (m.tokens / budget) * 100 + '%'
              : '0%',
          }"
        />
      </div>
      <output class="result">
        <b>{{ pack.items.length }} of 4 packed</b
        ><span>{{ pack.tokens }} used · {{ budget - pack.tokens }} free</span>
      </output>
      <div class="example-label">
        Illustrative scores and token estimates · Provisional
      </div>
    </div>
  </section>
</template>
<style scoped>
.assembly {
  scroll-margin-top: 84px;
  display: grid;
  grid-template-columns: 0.9fr 1.25fr;
  gap: 7%;
  align-items: center;
  padding: clamp(52px, 6vw, 92px) 0;
  border-bottom: 1px solid var(--line);
}
h2 {
  font-size: clamp(36px, 4vw, 62px);
  letter-spacing: -0.055em;
  margin: 16px 0 22px;
  line-height: 1.04;
  font-weight: 570;
}
p {
  font-size: 18px;
  margin: 0 0 20px;
}
.tip {
  font-size: 16px;
}
a {
  font-weight: 560;
  color: var(--signal);
}
.experiment {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: clamp(16px, 2.25vw, 34px);
  min-width: 0;
}
.headline,
.result {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 16px;
  font-weight: 550;
}
output {
  color: var(--signal);
  font:
    550 16px "Geist Mono Variable",
    monospace;
}
input {
  width: 100%;
  accent-color: var(--signal);
  height: 32px;
  cursor: pointer;
  margin: 12px 0;
}
.columns {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 14% 14% 17%;
  gap: 6px;
  padding: 10px 0;
  text-align: right;
  font-size: 13px;
  color: var(--muted);
  align-items: center;
}
.columns span:first-child {
  text-align: left;
  display: flex;
  align-items: center;
  gap: 10px;
}
.item {
  border-top: 1px solid var(--line);
  font-variant-numeric: tabular-nums;
  font-size: 14px;
}
.included {
  color: var(--ink);
  font-weight: 540;
}
.included span:last-child {
  color: var(--signal);
}
.assembly i {
  background: color-mix(
    in srgb,
    var(--signal) calc(100% - var(--n) * 22%),
    var(--ink)
  );
  display: block;
  flex: none;
  width: 10px;
  height: 10px;
}
.item:not(.included) i {
  background: none;
  border: 1px solid var(--line);
}
.stack {
  display: flex;
  overflow: hidden;
  background: repeating-linear-gradient(
    125deg,
    transparent 0 4px,
    var(--line) 4px 5px
  );
  margin: 20px 0 12px;
  border-radius: 4px;
}
.stack i {
  height: 26px;
  box-shadow: inset -2px 0 var(--panel);
}
@media (prefers-reduced-motion: no-preference) {
  .stack i {
    transition: width 0.23s ease-out;
  }
}
.result {
  font-size: 14px;
}
.example-label {
  margin-top: 14px;
  color: var(--muted);
  font-size: 13px;
}
@media (max-width: 900px) {
  .assembly {
    grid-template-columns: 100%;
    gap: 24px;
  }
}
@media (max-width: 540px) {
  .columns {
    font-size: 12px;
    grid-template-columns: 1fr 37px 41px 48px;
    gap: 4px;
  }
  .columns span:first-child {
    gap: 5px;
  }
  .headline,
  output {
    font-size: 14px;
  }
  .assembly i {
    width: 7px;
  }
  .result {
    font-size: 13px;
  }
}
</style>
