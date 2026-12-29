<script setup lang="ts">
import { requiredSample } from "../../shared/samples";
import { computed } from "#imports";
import type { activity } from "../data/context";
const { turns, timings, events, session } = defineProps<{
  turns: (string | undefined)[][];
  timings: {
    time: string;
    query: number;
    packed: number;
    input: string;
    output: string;
    operation: string;
  }[];
  events: ReturnType<typeof activity>;
  session: string;
}>();
const current = defineModel<number>({ required: true });
const rows = computed(() =>
  timings.length
    ? ["Recall", "Pack", "Model", "Operation", "Extraction", "Evidence"]
    : ["Message", "Operation", "Memory activity", "Outcome"],
);
function entries(i: number) {
  const turn = requiredSample(turns.at(i));
  const t = timings.at(i);
  const matches = events.filter((e) => e.turn === i + 1);
  if (!t)
    return [
      turn[0],
      turn[2] === "none" ? "No tool" : turn[2],
      matches.map((e) => e.action).join(" · ") || "—",
      turn[1],
    ];
  return [
    turn[4] + " recalled · " + t.query + " ms",
    t.packed.toLocaleString("en-US") + " / 4,096",
    turn[3] + " · " + t.input + " in / " + t.output + " out",
    turn[2],
    matches
      .filter((e) => e.action === "Extracted")
      .map((e) => e.memory.fields.Category)
      .join(", ") || "—",
    "Complete · fence 6",
  ];
}
</script>
<template>
  <article class="lanes">
    <h2>Turns as lanes</h2>
    <p>Select a turn to inspect its context and response.</p>
    <div class="lane-scroll">
      <div
        class="lanes-grid"
        :style="{
          gridTemplateColumns:
            '86px repeat(' + turns.length + ',minmax(138px,1fr))',
        }"
      >
        <div class="lane-label">
          <b>Stage</b
          ><span v-for="label in rows" :key="label">{{ label }}</span>
        </div>
        <button
          v-for="(turn, i) in turns"
          :key="i"
          :aria-pressed="current === i"
          @click="current = i"
          @focus="current = i"
          @mouseenter="current = i"
        >
          <b
            >Turn {{ i + 1 }} <small>{{ timings.at(i)?.time }}</small></b
          >
          <span v-for="(entry, j) in entries(i)" :key="j"
            >{{ entry }}
            <i
              v-if="timings.at(i) && j === 1"
              :style="{ width: (timings.at(i)!.packed / 4096) * 100 + '%' }"
            />
            <i
              v-if="timings.at(i) && j === 2"
              :style="{ width: (parseFloat(turn[3]!) / 1.4) * 100 + '%' }"
            />
          </span>
        </button>
      </div>
    </div>
  </article>
  <article>
    <h2>Turn requests</h2>
    <a
      v-for="(turn, i) in turns"
      :key="i"
      class="event"
      :href="'#session-conversation/' + session + '/turn-' + (i + 1)"
    >
      <code>T{{ i + 1 }}</code
      ><span>{{ turn[0] }}</span
      ><span class="push">{{ turn[3] }} →</span></a
    >
  </article>
</template>
<style scoped>
.lane-scroll {
  overflow: auto;
}
.lanes-grid {
  display: grid;
  align-items: stretch;
  font-size: 12px;
}
.lanes-grid button,
.lane-label {
  display: grid;
  grid-row: 1 / span 7;
  align-items: stretch;
  grid-template-rows: subgrid;
  text-align: left;
  gap: 0;
  padding: 0;
}
.console .lanes-grid button {
  display: grid;
  text-align: left;
  align-content: start;
  padding: 0;
  min-height: 0;
  border: 1px solid transparent;
}
.console .lanes-grid button[aria-pressed="true"] {
  border-color: var(--ix-line-strong);
}
.lanes-grid button:hover {
  background: var(--ix-raised);
}
.lanes-grid b,
.lanes-grid span {
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 13px 9px;
  min-height: 56px;
  line-height: 1.45;
}
.lanes-grid span {
  border-top: var(--rule);
}
.lane-label {
  color: var(--sub);
  position: sticky;
  left: 0;
  background: var(--ix-surface);
  z-index: 1;
}
.lanes-grid small {
  display: block;
}
.lanes-grid i {
  display: block;
  background: var(--ix-fg-2);
  height: 4px;
  margin-top: 7px;
  border-radius: 4px;
}
.lanes-grid span:nth-child(3) i {
  background: var(--amber);
}
@media (min-width: 1700px) {
  .lanes-grid {
    font-size: 14px;
  }
  .lanes-grid span {
    padding: 20px 12px;
  }
}
</style>
