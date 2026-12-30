<script setup lang="ts">
import { useAppConfig } from "#imports";
import { benchmarkPage } from "../data/navigation";
const run = useAppConfig().showcase.benchmark;
const stats = run.k6;
const metrics = [
  ["p50", stats.p50_ms],
  ["p95", stats.p95_ms],
  ["p99", stats.p99_ms],
] as const;
</script>
<template>
  <section class="feature bench">
    <div>
      <small>03 / Performance</small>
      <h2>How much time does the proxy add?</h2>
      <p>
        This warm-path run excludes model provider time. The pass criterion uses
        the mean. The p99 shown here describes this run only.
      </p>
      <NuxtLink :to="benchmarkPage">Explore benchmark results →</NuxtLink>
    </div>
    <div class="plot">
      <div class="plot-title">
        <b>Proxy overhead</b
        ><span>{{ stats.vus }} virtual users · {{ stats.duration_s }} s</span>
      </div>
      <div v-for="[name, value] in metrics" :key="name" class="plot-row">
        <code>{{ name }}</code>
        <div>
          <div :style="{ width: (100 * value) / stats.p99_ms + '%' }" />
        </div>
        <strong>{{ value.toFixed(2) }} ms</strong>
      </div>
      <a :href="run.run_url"
        >{{ run.profile }} · {{ run.timestamp.slice(0, 10) }} ·
        {{ run.short_sha }} ↗</a
      >
    </div>
  </section>
</template>
