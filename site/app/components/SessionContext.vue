<script setup lang="ts">
import { computed } from "#imports";
import { type Sample, title, link } from "../data/console";
import { activity } from "../data/context";
const { row, detail = false } = defineProps<{
  row: Sample;
  detail?: boolean;
}>();
const events = computed(() => activity(row));
</script>
<template>
  <template v-if="!detail">
    <small>{{ row.fields.Agent }} · {{ row.fields.User }}</small>
    <h3>First and last message</h3>
    <b>User · {{ row.fields.When }}</b>
    <p>{{ title(row) }}</p>
    <b>{{
      row.fields.Status === "completed" ? row.fields.Agent : "Last event"
    }}</b>
    <p>{{ row.fields["Last event"] }}</p>
  </template>
  <h3>Memory activity</h3>
  <small>{{ row.fields["Recall / writes"] }} · recall / writes</small>
  <a
    v-for="e in events"
    :key="e.memory.id + e.turn"
    class="related-link"
    :href="link('memories', e.memory)"
  >
    <small>T{{ e.turn }} · {{ e.action }} · {{ e.score }}</small
    >{{ title(e.memory) }}</a
  >
  <FieldList
    :fields="{
      Tools: row.fields.Tools!,
      Turns: row.fields.Turns!,
      Tokens: row.fields.Tokens!,
      Latency: row.fields.Latency!,
    }"
  />
</template>
