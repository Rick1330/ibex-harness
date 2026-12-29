<script setup lang="ts">
import { requiredSample, ownValue } from "../../shared/samples";
import { definePageMeta, provide, ref, useFetch, useHead, useSeoMeta, watch } from "#imports";
import "~/assets/console.css"
import { tables } from "../data/console";
definePageMeta({layout:false,footer:false})
useSeoMeta({robots:"noindex, follow"})
defineOptions({ name: "DemoPage" });
useHead({ title: "Illustrative demo · IBEX Harness" });
const { data, error, refresh } = useFetch("/fixtures/snapshot.json", {
  server: false,
  deep: false,
});
const ready = ref(false);
function fieldsFor(kind: string, id: string) {
  const table = requiredSample(ownValue(tables, kind));
  return requiredSample(table.rows.find(row => row.id === id)).fields;
}
watch(
  data,
  (snapshot) => {
    if (!snapshot) return;
    Object.assign(tables, snapshot.illustrations);
    for (const a of snapshot.agents.data) {
      const fields = fieldsFor("agents", a.slug);
      fields.Agent = a.name;
      fields.Model = a.default_model || "—";
      fields.Provider = a.default_provider || "—";
      fields.Status = a.status;
      fields.Memories = String(a.total_memories);
    }
    for (const session of snapshot.sessions.data) {
      const fields = fieldsFor("sessions", session.id.slice(0, 8));
      fields.Turns = String(session.turn_count);
      fields.Latency = (session.total_latency_ms / 1000).toFixed(1) + " s";
      fields.Model = session.model;
    }
    for (const m of snapshot.memories.data) {
      const fields = fieldsFor("memories", m.id.slice(0, 8));
      fields.Retrieved = String(m.retrieval_count);
      fields.Category = m.category;
      fields.Visibility = m.visibility;
    }
    for (const d of snapshot.directives.data)
      fieldsFor("directives", d.agent_slug).Injection = d.injection_mode;
    for (const t of snapshot.explore.items) {
      const fields = fieldsFor("explore", t.trace_id);
      fields.Status = t.status;
      fields.Evidence = t.evidence.completeness;
    }
    ready.value = true;
  },
  { immediate: true },
);
provide("demoSnapshot", data);
</script>
<template>
  <ClientOnly
    ><ConsoleDemo v-if="ready" />
    <p v-else-if="error" role="alert">
      Sample workspace could not load. <button @click="refresh()">Retry</button>
    </p>
    <p v-else>Loading sample workspace…</p></ClientOnly
  >
</template>
