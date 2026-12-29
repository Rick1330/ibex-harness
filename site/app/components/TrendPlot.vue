<script setup lang="ts">
import { requiredSample, ownValue } from "../../shared/samples";
import { computed, ref } from "#imports";
import data from "../data/trends.json";
const { metric } = defineProps<{ metric: keyof typeof data }>();
const labels = {
  drift: ["Recall packed tokens per turn", "30 d baseline", "This week", "tok"],
  tokens: ["Tokens by interval", "Input", "Output", "k"],
  latency: ["Model latency", "p50", "p95", "ms"],
} as const;
const [heading, a, b, unit] = requiredSample(ownValue(labels, metric));
const series = requiredSample(ownValue(data, metric));
const max = Math.max(...series.flat()) * 1.1;
const index = ref(95);
const time = computed(() =>
  new Date((index.value * 15 + 540) * 60000).toISOString().slice(11, 16),
);
const x = (i: number) => (i / 95) * 1000;
function move(event: PointerEvent) {
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
  index.value = Math.max(
    0,
    Math.min(95, Math.round(((event.clientX - box.left) / box.width) * 95)),
  );
}
</script>
<template>
  <article class="trend">
    <div class="tools">
      <h2>{{ heading }}</h2>
      <code class="push">{{ time }} UTC</code>
    </div>
    <div class="tools">
      <b>{{ a }} · {{ series[0]![index] }} {{ unit }}</b
      ><b class="second">{{ b }} · {{ series[1]![index] }} {{ unit }}</b>
    </div>
    <div class="graph" @pointermove="move">
      <svg viewBox="0 0 1000 180" preserveAspectRatio="none" aria-hidden="true">
        <path
          v-for="(values, i) in series"
          :key="i"
          :d="
            values
              .map(
                (v, j) =>
                  (j ? 'L' : 'M') + x(j) + ',' + (175 - (v / max) * 170),
              )
              .join(' ')
          "
          :class="{ second: i === 1 }"
          fill="none"
          stroke="currentColor"
          vector-effect="non-scaling-stroke"
          stroke-width="2"
        />
        <path
          :d="'M' + x(index) + ' 0v180'"
          stroke="currentColor"
          stroke-dasharray="4 4"
        />
      </svg>
      <input
        v-model.number="index"
        type="range"
        min="0"
        max="95"
        :aria-label="heading"
        :aria-valuetext="time + ' UTC'"
      >
    </div>
    <div class="axis">
      <span
        v-for="item in ['09:00', '15:00', '21:00', '03:00', '09:00 UTC']"
        :key="item"
        >{{ item }}</span
      >
    </div>
  </article>
</template>
<style scoped>
.trend {
  margin-bottom: 14px;
}
.graph {
  position: relative;
  background: repeating-linear-gradient(
    to top,
    var(--ix-line) 0 1px,
    transparent 1px 25%
  );
}
.graph svg {
  width: 100%;
  height: 165px;
  display: block;
}
.graph input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  cursor: crosshair;
  margin: 0;
}
.graph:focus-within {
  outline: 2px solid currentColor;
}
.second {
  color: var(--amber);
}
</style>
