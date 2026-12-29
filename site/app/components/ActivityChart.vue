<script setup lang="ts">
import { requiredSample } from "../../shared/samples";
import { computed, ref } from "#imports";
import series from "../data/activity.json";
const { kind, agent = "" } = defineProps<{ kind: string; agent?: string }>();
const activity = kind === "explore" ? series.explore : series.sessions;
const data = agent ? series.agent : activity;
const bins = Array.from({ length: data.length / 2 }, (_, i) => ({
  time:
    String((9 + Math.floor(i / 4)) % 24).padStart(2, "0") +
    ":" +
    String((i % 4) * 15).padStart(2, "0"),
  ok: requiredSample(data.at(2 * i)),
  errors: requiredSample(data.at(2 * i + 1)),
}));
const index = ref(0);
const current = computed(() => requiredSample(bins.at(index.value)));
</script>
<template>
  <article class="activity">
    <div class="tools">
      <b>{{ kind === "explore" ? "Runs" : "Sessions" }} over time</b
      ><small>{{ agent || "Organization" }} · 24 h snapshot</small>
      <span class="push">{{ current.time }} UTC</span
      ><span class="ok">{{ current.ok }} ok</span
      ><span class="error">{{ current.errors }} errors</span>
    </div>
    <div class="plotarea">
      <div class="ticks"><span>19</span><span>10</span><span>0</span></div>
      <div class="bars">
        <button
          v-for="(bucket, i) in bins"
          :key="bucket.time"
          :tabindex="index === i ? 0 : -1"
          :class="{ current: i === index }"
          :aria-label="
            bucket.time +
            ' · ' +
            bucket.ok +
            ' ok · ' +
            bucket.errors +
            ' errors'
          "
          @mouseenter="index = i"
          @focus="index = i"
          @click="index = i"
          @keydown.left.prevent="
            (
              ($event.currentTarget as HTMLElement)
                .previousElementSibling as HTMLElement
            )?.focus()
          "
          @keydown.right.prevent="
            (
              ($event.currentTarget as HTMLElement)
                .nextElementSibling as HTMLElement
            )?.focus()
          "
        >
          <i :style="{ height: (bucket.errors / 19) * 100 + '%' }" /><i
            :style="{ height: (bucket.ok / 19) * 100 + '%' }"
          />
        </button>
      </div>
    </div>
    <div class="axis">
      <span>09:00</span><span>15:00</span><span>21:00</span><span>03:00</span
      ><span>09:00</span>
    </div>
  </article>
</template>
<style scoped>
.console .activity {
  margin: 12px 0;
  padding: 12px 16px;
}
.activity .tools {
  margin-bottom: 8px;
}
.plotarea {
  display: flex;
  gap: 10px;
}
.ticks {
  flex: 0 0 16px;
  white-space: nowrap;
  text-align: right;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  font-size: 11px;
  color: var(--sub);
}
.activity .bars {
  flex: 1;
  height: 86px;
}
.axis {
  margin: 5px 0 0 24px;
  font-size: 11px;
}
.ok::before,
.error::before {
  content: "";
  display: inline-block;
  background: var(--ice);
  border-radius: 50%;
  width: 6px;
  height: 6px;
  margin-right: 5px;
}
.error::before {
  background: var(--ix-crit);
}
</style>
