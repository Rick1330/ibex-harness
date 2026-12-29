<script setup lang="ts">
import { requiredSample } from "../../shared/samples";
import { computed, ref } from "#imports";
import { metrics, bars, lines } from "../data/overview.json";
import { related, link } from "../data/console";
const destinations = [
  "explore",
  "explore",
  "explore",
  "evidence",
  "platform",
  "agents",
];
const selected = ref(95);
const buckets = Array.from({ length: 96 }, (_, i) => ({
  time:
    String((9 + Math.floor(i / 4)) % 24).padStart(2, "0") +
    ":" +
    String((i % 4) * 15).padStart(2, "0"),
  ok: requiredSample(bars.at(i * 2)),
  errors: requiredSample(bars.at(i * 2 + 1)),
  latency: lines.map((line) =>
    Math.round(
      ((228 - Number(line.split(" ").at(i)?.split(",")[1])) * 5210) / 218,
    ),
  ),
}));
const point = computed(() => requiredSample(buckets.at(selected.value)));
const changes = [
  ["11:30", "ClickHouse reported degraded", "platform/clickhouse"],
  [
    "11:18",
    "Support Concierge resolved directive v4",
    "directive-detail/support-concierge",
  ],
  ["10:56", "Delivery failed for run 5e1a7c39", "deliveries/5e1a7c39"],
  ["09:41", "Backup verified for the 03:00 UTC set", "platform/object-store"],
  ["09:12", "Billing Helper switched model", "agent-config/billing-helper"],
  ["08:30", "ClickHouse erasure receipt failed", "erasure-receipt"],
] as const;
const findings = [
  [
    "ClickHouse is degraded",
    "Projections trail by 8.8 s",
    "platform/clickhouse",
  ],
  ["6 deliveries did not settle", "4 failed · 2 poisoned", "deliveries"],
  [
    "No restore drill recorded",
    "Last backup 21 Nov · 03:00 UTC",
    "platform/object-store",
  ],
  ["1 erasure failed", "ClickHouse needs a manual review", "erasure-receipt"],
] as const;
const capture = [
  ["Complete", 1089],
  ["Partial", 38],
  ["Sampled", 21],
  ["Late", 9],
  ["Redacted", 16],
  ["Other", 11],
] as const;
const feeds = [
  ["overview.read", "ok", "11:52:10"],
  ["platform.health", "degraded", "11:52:10"],
  ["evidence.summary", "ok", "11:52:09"],
  ["traces.read", "ok", "11:52:09"],
  ["sessions.read", "ok", "11:52:09"],
] as const;
const limit = ref(5);
</script>
<template>
  <h1>Overview</h1>
  <p>Memory and context activity · Last 24 hours · UTC</p>
  <a class="warning card" href="#platform/clickhouse"
    ><b>Context is flowing. One dependency is degraded.</b><br >ClickHouse
    projections trail the outbox by 8.8 s. Requests are still being served.
    Inspect platform →</a
  >
  <fieldset class="metrics" aria-label="Overview metrics">
    <a
      v-for="(m, i) in metrics"
      :key="m.label"
      class="card"
      :href="'#' + destinations[i]"
      ><small>{{ m.label }}</small
      ><strong>{{ m.value }}</strong>
      <svg viewBox="0 0 84 22" aria-hidden="true">
        <path :d="m.path" fill="currentColor" opacity=".13" />
        <path
          :d="m.path.split(' L84,22')[0]"
          fill="none"
          stroke="currentColor"
        /></svg
      >{{ m.delta }}</a
    >
  </fieldset>
  <div class="charts">
    <article>
      <h2>
        Runs and errors
        <small
          >{{ point.time }} · {{ point.ok }} ok ·
          {{ point.errors }} errors</small
        >
      </h2>
      <div class="bars">
        <span class="marker">v4</span><span class="marker outage">Degraded</span
        ><button
          v-for="(bucket, i) in buckets"
          :key="i"
          :aria-label="bucket.time + ' UTC'"
          :tabindex="selected === i ? 0 : -1"
          :class="{ current: i === selected }"
          @mouseenter="selected = i"
          @focus="selected = i"
          @click="selected = i"
          @keydown.right.prevent="
            (
              ($event.currentTarget as HTMLElement)
                .nextElementSibling as HTMLElement
            )?.focus()
          "
          @keydown.left.prevent="
            (
              ($event.currentTarget as HTMLElement)
                .previousElementSibling as HTMLElement
            )?.focus()
          "
        >
          <i :style="{ height: (bucket.errors / 21) * 100 + '%' }" /><i
            :style="{ height: (bucket.ok / 21) * 100 + '%' }"
          />
        </button>
      </div>
      <div class="axis">
        <span
          v-for="(hour, index) in ['09', '15', '21', '03', '09']"
          :key="index"
          >{{ hour }}:00</span
        >
      </div>
    </article>
    <article>
      <h2>
        Latency
        <small
          >p50 {{ point.latency[0] }} ms · p95 {{ point.latency[1] }} ms</small
        >
      </h2>
      <svg
        class="latency"
        viewBox="58 10 596 218"
        preserveAspectRatio="none"
        role="img"
        aria-label="Latency over 24 hours"
      >
        <path d="M58 102 H654" stroke="currentColor" stroke-dasharray="4 5" />
        <path
          v-for="(line, i) in lines"
          :key="i"
          :d="line"
          fill="none"
          stroke-width="2"
          :stroke="i ? 'var(--amber)' : 'var(--ice)'"
        />
        <path
          :d="'M' + (58 + (596 * selected) / 95) + ' 10v218'"
          stroke="currentColor"
        />
      </svg>
      <div class="axis">
        <span>09:00</span><span>p95 budget · 3 s</span><span>09:00</span>
      </div>
    </article>
  </div>

  <div class="snapshot">
    <article>
      <h2>What changed</h2>
      <a
        v-for="[time, change, target] in changes"
        :key="time"
        class="event"
        :href="'#' + target"
        ><code>{{ time }}</code
        >{{ change }}<span class="push">→</span></a
      >
    </article>
    <article>
      <h2>Needs attention</h2>
      <a
        v-for="[issue, note, target] in findings"
        :key="issue"
        class="event"
        :href="'#' + target"
        ><span
          ><b>{{ issue }}</b
          ><small>{{ note }}</small></span
        ><span class="push">→</span></a
      >
    </article>
  </div>
  <article class="recent">
    <div class="tools">
      <h2>Recent runs</h2>
      <a class="push" href="#explore">Open in Explore →</a>
    </div>
    <div class="run">
      <small
        v-for="name in [
          'Trace',
          'Agent',
          'Model',
          'Recall',
          'Tools',
          'Duration',
          'Evidence',
          'At',
        ]"
        :key="name"
        >{{ name }}</small
      >
    </div>
    <a
      v-for="r in related('explore').slice(0, limit)"
      :key="r.id"
      class="run"
      :href="link('explore', r)"
      ><code>{{ r.id }}</code
      ><span
        v-for="field in [
          'Agent',
          'Model',
          'Recall',
          'Tools',
          'Duration',
          'Evidence',
          'At',
        ]"
        :key="field"
        ><span
          :class="{ badge: field === 'Evidence' }"
          :data-value="r.fields[field]"
          >{{ r.fields[field] }}</span
        ></span
      ></a
    >
    <button @click="limit = limit === 5 ? 26 : 5">
      {{ limit === 5 ? "Show all 26 runs" : "Show fewer runs" }}
    </button>
  </article>
  <details class="diagnostics">
    <summary>
      Capture completeness and source status · 1,089 complete · event stream
      offline
    </summary>
    <div class="snapshot">
      <article>
        <h2>Capture completeness</h2>
        <a
          v-for="[name, total] in capture"
          :key="name"
          class="event"
          href="#evidence"
          ><span>{{ name }}</span
          ><meter :value="total" max="1184" :aria-label="name" /><code>{{
            total.toLocaleString("en-US")
          }}</code></a
        >
      </article>
      <article>
        <h2>Source status</h2>
        <a
          v-for="[feed, state, time] in feeds"
          :key="feed"
          class="event"
          :href="'#coverage/operator-' + feed.replace('.', '-') + '-v1'"
          ><code>{{ feed }}</code
          ><span class="push badge" :data-value="state">{{ state }}</span
          ><small>{{ time }}</small></a
        >
        <a class="event" href="#platform/event-stream"
          >Event stream<span class="push">Offline · snapshot</span></a
        >
      </article>
    </div>
  </details>
  <details>
    <summary>Chart data · 15-minute intervals</summary>
    <div class="intervals">
      <table>
        <thead>
          <tr>
            <th
              v-for="item in ['UTC', 'OK', 'Errors', 'p50 ms', 'p95 ms']"
              :key="item"
            >
              {{ item }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="b in buckets" :key="b.time">
            <td>{{ b.time }}</td>
            <td>{{ b.ok }}</td>
            <td>{{ b.errors }}</td>
            <td v-for="(v, i) in b.latency" :key="i">{{ v }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </details>
</template>
<style scoped>
.snapshot {
  display: grid;
  gap: 14px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin: 14px 0;
}
.snapshot article {
  height: 100%;
}
.snapshot .event {
  gap: 8px;
  flex-wrap: nowrap;
  min-height: 42px;
}
.snapshot small {
  display: block;
}
.snapshot meter {
  margin-left: auto;
  width: 40%;
  height: 9px;
}
.snapshot meter + code {
  width: 48px;
  text-align: right;
}
.recent .tools {
  margin-bottom: 6px;
}
.run {
  display: grid;
  grid-template-columns: 1fr 2fr 1.7fr 0.65fr 0.65fr 0.8fr 1fr 0.55fr;
  gap: 12px;
  align-items: center;
  padding: 10px 4px;
  border-top: var(--rule);
  font-size: 13px;
}
.run:hover,
.snapshot a:hover {
  background: var(--ix-raised);
}
.recent button {
  margin-top: 8px;
  font-size: 12px;
}
.intervals {
  max-height: 270px;
  overflow: auto;
  padding: 8px;
}
.intervals th {
  position: sticky;
  top: 0;
  background: var(--ix-surface);
}
.intervals td {
  padding: 6px;
  border-top: var(--rule);
}
@media (min-width: 1710px) {
  .snapshot {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 900px) {
  .run {
    grid-template-columns: 1fr 1.6fr 1fr 0.7fr;
  }
  .run > *:nth-child(n + 3):nth-child(-n + 6) {
    display: none;
  }
}
@media (max-width: 720px) {
  .snapshot {
    grid-template-columns: 1fr;
  }
  .run {
    grid-template-columns: 1fr 1.6fr 1fr;
    gap: 6px;
  }
  .run > *:last-child {
    display: none;
  }
}
</style>
