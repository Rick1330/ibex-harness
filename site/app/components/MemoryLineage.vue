<script setup lang="ts">
import { type Sample, link, title, related } from "../data/console";
import { sources, retrievals } from "../data/context";
const { row } = defineProps<{ row: Sample }>();
const f = row.fields;
const uses = retrievals(row);
const source = related("sessions").find((s) =>
  f["Extracted from"]?.includes(s.id),
);

const versions: Record<string, string> = { "2b70d9e3": "7d18c6a9", "7d18c6a9": "2b70d9e3" };
const previous = versions[row.id];
const replacement = related("memories").find((r) => r.id === previous);
</script>
<template>
  <h2>Memory lineage</h2>
  <p>Origin, changes and use</p>
  <div
    v-if="f.Status !== 'deleted'"
    class="lineage-map"
    aria-label="Memory path"
  >
    <div class="origin">
      <a
        v-if="source"
        :href="
          link(
            'sessions',
            source,
            'turn-' + f['Extracted from']?.split('· T')[1],
          )
        "
        ><small>Source</small>{{ f["Extracted from"] }}</a
      >
      <span v-else>Policy import</span>
      <a v-if="replacement" :href="link('memory-lineage', replacement)"
        ><small>{{
          f.Status === "active" ? "Supersedes" : "Replaced by"
        }}</small
        >{{ title(replacement) }}</a
      >
    </div>
    <div class="record">
      <small>{{ f.Status }} · {{ f.Confidence }}</small
      >{{ title(row) }}
    </div>
    <div class="uses">
      <a
        v-for="e in uses"
        :key="e.session.id + e.turn"
        :href="link('sessions', e.session, 'turn-' + e.turn)"
        ><small>{{ e.packed ? "Packed" : "Excluded" }} · {{ e.score }}</small
        >{{ e.session.id }} · T{{ e.turn }}</a
      >
    </div>
  </div>
  <h3>Lifecycle events</h3>
  <ol class="chain">
    <li>
      <small>{{ f["Extracted from"] }}</small>
      <h3>
        {{
          f.Status === "deleted"
            ? "Erasure marker"
            : f["Extracted from"] === "import"
              ? "Imported policy"
              : "Source message"
        }}
      </h3>
      {{ sources[row.id] || "Source content removed." }}
    </li>
    <li v-if="sources[row.id]">
      <small>{{ f.Created }} · Confidence {{ f.Confidence }}</small>
      <h3>{{ f.Category }} · {{ f.Agent }}</h3>
      <span v-if="row.id === '8e2c4a1f'"
        >extract_v2 · gpt-4.1-mini · nearest match 0.81, below merge threshold
        0.88</span
      >
      <span v-else>{{ f.Tags }}</span>
    </li>
    <li v-if="replacement">
      <small>{{ f.Status === "active" ? "Supersedes" : "Replaced by" }}</small
      ><a :href="link('memory-lineage', replacement)"
        >{{ title(replacement) }} →</a
      >
    </li>
    <li v-if="row.id === '8e2c4a1f'">
      <small>21 Nov · 14:02</small>
      <h3>Preference confirmed</h3>
      Confidence rose from 0.88 to 0.92. A refund preference rule pinned the
      record on 22 Nov.
    </li>
    <li>
      <small>{{ row.id }} · {{ f.Status }}</small>
      <h3>{{ title(row) }}</h3>
      <a v-if="f.Retrieved !== '0'" :href="link('memory-retrievals', row)"
        >Inspect retrievals · {{ f.Retrieved }} →</a
      >
    </li>
  </ol>
</template>
<style scoped>
.chain {
  list-style: none;
  padding: 0 0 0 8px;
}
.chain li {
  position: relative;
  padding: 0 0 22px 24px;
  border-left: 1px solid var(--ix-line-strong);
  font-size: 14px;
}
.chain li:last-child {
  border: 0;
  padding-bottom: 0;
}
.chain li::before {
  content: "";
  position: absolute;
  left: -5px;
  top: 3px;
  width: 8px;
  height: 8px;
  border: 1px solid var(--ix-fg-2);
  border-radius: 50%;
  background: var(--ix-surface);
}
.chain li:last-child::before {
  background: var(--ix-fg-1);
}
.chain small,
.chain a {
  display: block;
}
.chain a:hover {
  text-decoration: underline;
}
.console .chain h3 {
  margin: 5px 0;
  font-size: 15px;
}

.lineage-map {
  display: grid;
  grid-template-columns: 1fr 1.15fr 1fr;
  align-items: center;
  gap: 24px;
  padding: 22px 14px;
  margin: 16px 0;
  background: radial-gradient(var(--ix-line) 1px, transparent 1px) center/12px
    12px var(--ix-canvas);
  border: var(--rule);
  border-radius: 8px;
  font-size: 12px;
}
.origin,
.uses {
  display: grid;
  gap: 10px;
  position: relative;
}
.lineage-map a,
.lineage-map span,
.record {
  position: relative;
  display: block;
  border: var(--rule);
  padding: 11px;
  border-radius: 6px;
  background: var(--ix-surface);
}
.lineage-map a:hover,
.record {
  background: var(--ix-raised);
  border-color: var(--sub);
}
.lineage-map small {
  display: block;
  margin-bottom: 4px;
}
.record::before,
.record::after,
.origin > *::after,
.uses > a::before {
  content: "";
  position: absolute;
  width: 13px;
  height: 1px;
  background: var(--sub);
  top: 50%;
}
.record::before,
.uses > a::before {
  right: 100%;
}
.record::after,
.origin > *::after {
  left: 100%;
}
.origin:after,
.uses:before {
  content: "";
  position: absolute;
  top: 50%;
  height: 0;
  width: 1px;
  background: var(--sub);
}
.origin:after {
  right: -12px;
}
.uses:before {
  left: -12px;
}
.origin:has(> :nth-child(2)):after,
.uses:has(> :nth-child(2)):before {
  top: 24%;
  height: 52%;
}
.uses:has(> :nth-child(3)):before {
  top: 15%;
  height: 70%;
}
@media (max-width: 1100px) {
  .lineage-map {
    grid-template-columns: 1fr;
    gap: 14px;
  }
  .lineage-map *::before,
  .lineage-map *::after {
    display: none;
  }
  .lineage-map .record::before,
  .lineage-map .record::after {
    display: block;
    height: 15px;
    width: 1px;
    left: 50%;
    top: -15px;
  }
  .lineage-map .record::after {
    top: 100%;
  }
}
</style>
