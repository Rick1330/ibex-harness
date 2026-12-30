<script setup lang="ts">
import { computed } from "#imports";
import { link, related, title, type Sample } from "../data/console";
import { sources, retrievals } from "../data/context";
const { row, mode = "preview" } = defineProps<{ row: Sample; mode?: string }>();
const f = computed(() => row.fields);
const source = computed(() =>
  related("sessions").find((s) => f.value["Extracted from"]?.includes(s.id)),
);
const events = computed(() => retrievals(row));
</script>
<template>
  <template v-if="mode !== 'memory-retrievals' && sources[row.id]">
    <h3>
      {{
        f["Extracted from"] === "import"
          ? "Imported rule"
          : f.Status === "quarantined"
            ? "Review reason"
            : "Extracted from"
      }}
    </h3>
    <blockquote>{{ sources[row.id] }}</blockquote>
    <a
      v-if="source"
      :href="
        link('sessions', source, 'turn-' + f['Extracted from']?.split('· T')[1])
      "
      >{{ f["Extracted from"] }} →</a
    >
    <FieldList
      v-if="mode === 'preview'"
      :fields="{
        Agent: f.Agent!,
        Confidence: f.Confidence!,
        Retrieved: f.Retrieved + ' times',
        Created: f.Created!,
        Visibility: f.Visibility === 'org' ? 'Organization-wide' : (f.Visibility ?? 'Unknown'),
      }"
    />
  </template>
  <template v-if="events.length">
    <h3>
      {{
        mode === "memory-retrievals" ? "Retrieval samples" : "Recent retrievals"
      }}
    </h3>
    <a
      v-for="e in events"
      :key="e.session.id + e.turn"
      class="related-link"
      :href="link('sessions', e.session, 'turn-' + e.turn)"
    >
      {{ title(e.session)
      }}<small
        >T{{ e.turn }} · {{ e.score }} ·
        {{ e.packed ? "packed" : "excluded" }} ·
        {{ e.session.fields.When }}</small
      ></a
    >
  </template>
  <p v-else-if="f.Status === 'deleted'">
    The erasure receipt retains no message or retrieval content.
    <a class="related-link" href="#erasure-receipt">Inspect store confirmations →</a>
  </p>
</template>
