<script setup lang="ts">
import { related } from "../data/console";
const emit = defineEmits<{ select: [id: string] }>();
const stores = related("erasure-receipt");
const confirmed = stores.filter(row => row.fields.State === "succeeded").length;
</script>
<template>
  <article class="receipt">
    <div>
      <small>Deletion progress</small>
      <h2>{{ confirmed }} of {{ stores.length }} stores confirmed</h2>
      <p>Only store acknowledgements count toward completion. The receipt contains no conversation text.</p>
    </div>
    <div class="stores">
      <a
        v-for="row in stores"
        :key="row.id"
        :href="'#erasure-receipt/' + row.id"
        :class="{ failed: row.fields.State === 'failed' }"
        @click.exact="emit('select', row.id)"
      >
        <strong>{{ row.fields.Store }}</strong>
        <span>{{ row.fields.State }} · {{ row.fields.At }}</span>
      </a>
    </div>
  </article>
</template>
<style scoped>
.receipt {
  display: grid;
  grid-template-columns: minmax(230px, 1fr) 2fr;
  gap: 24px;
  align-items: center;
  margin-bottom: 18px;
}
.receipt p { margin: 0; color: var(--ix-fg-2); }
.stores { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
.stores a {
  padding: 12px 8px;
  border-top: 3px solid var(--ix-ok);
  background: var(--ix-ok-tint);
}
.stores a.failed { border-color: var(--ix-crit); background: var(--ix-crit-tint); }
.stores a:hover { text-decoration: underline; }
.stores span { display: block; margin-top: 6px; font-size: 13px; }
@media (max-width: 1140px) { .receipt { grid-template-columns: 1fr; gap: 14px; } }
@media (max-width: 760px) { .stores { grid-template-columns: repeat(2, 1fr); } }
</style>
