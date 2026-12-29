<script setup lang="ts">
import { ownValue } from "../data/samples";
import { computed, ref, toRaw, useState, watch } from "#imports";
import {
  type Sample,
  title,
  link,
  related,
  tabs,
  label,
} from "../data/console";
const props = defineProps<{
  kind: string;
  agent?: Sample;
  selectedId?: string;
}>();
const rows = related(props.kind, props.agent?.fields.Agent);
const keys = Object.keys(rows.at(0)?.fields || {});
const fields: Record<string, string[]> = {
  "audit-log": ["Action", "Actor", "Target", "Outcome", "When"],
  incidents: ["Incident", "Severity", "State", "Owner", "Opened"],
  sessions: ["Conversation", "Status", "Agent", "Turns", "Latency", "When"],
  memories: ["Memory", "Status", "Category", "Confidence", "Retrieved"],
  agents: [
    "Agent",
    "Sessions, 24 h",
    "Error rate",
    "Latency p95",
    "Memories",
    "Last",
  ],
  explore: ["Trace", "Agent", "Duration", "Evidence", "At"],
};
const defaults = (ownValue(fields, props.kind) ?? keys.slice(0, 5)).filter(
  (k) => !props.agent || k !== "Agent",
);
const columnKeys = keys.filter((key) => !props.agent || key !== "Agent");
const columns = ref([...defaults]);

const facets = new Set(keys.filter(
  (k) =>
    [
      "Status",
      "Agent",
      "User",
      "Model",
      "Category",
      "State",
      "Provider",
      "Evidence",
      "Injection",
      "Role",
      "Scope",
      "Severity",
      "Outcome",
      "Origin",
      "Action",
      "Destination",
      "Server",
    ].includes(k) && new Set(rows.map((r) => ownValue(r.fields, k))).size > 1,
));
const firstFacet = facets.values().next().value;
const primary = ["sessions", "memories", "explore"].includes(props.kind);
const filtersOpen = ref(primary && matchMedia("(min-width:1141px)").matches);
const listKey = props.kind + "-" + (props.agent?.id || "all");
const blank = () => ({
  query: "",
  facet: {} as Record<string, string[]>,
  preset: "",
  group: "",
});
const state = useState("filters-" + listKey, blank);
const hovered = useState("selected-" + listKey, () => "");
const saved = useState<ReturnType<typeof blank>[]>(
  "saved-" + listKey,
  () => [],
);
const presets: Record<string, Record<string, (r: Sample) => boolean>> = {
  "audit-log": {
    "Needs attention": (r) => r.fields.Outcome !== "applied",
    Denied: (r) => r.fields.Outcome === "rejected",
    "Policy changes": (r) => ownValue(r.fields, "Action")?.includes("policy") ?? false,
  },
  incidents: {
    Open: (r) => r.fields.State !== "resolved",
    Unassigned: (r) => r.fields.Owner === "Unassigned",
  },
  agents: {
    Active: (r) => r.fields.Status === "active",
    Inactive: (r) => r.fields.Status !== "active",
    "Error rate ≥ 1%": (r) =>
      Number.parseFloat(r.fields["Error rate"] ?? "") >= 1,
  },
  sessions: {
    Errored: (r) => r.fields.Status === "errored",
    "Slow (>10 s)": (r) => Number.parseFloat(ownValue(r.fields, "Latency") ?? "") > 10,
    "Memory extracted": (r) => /↑[1-9]/.test(r.fields["Recall / writes"] ?? ""),
  },
  memories: {
    "Never retrieved": (r) => r.fields.Retrieved === "0",
    Quarantined: (r) => r.fields.Status === "quarantined",
    "Contains PII": (r) => ownValue(r.fields, "Tags")?.includes("PII") ?? false,
    Superseded: (r) => r.fields.Status === "superseded",
    Imported: (r) => r.fields["Extracted from"] === "import",
  },
  explore: {
    "Partial evidence": (r) => r.fields.Evidence === "partial",
    "Slow (>5 s)": (r) => Number.parseFloat(ownValue(r.fields, "Duration") ?? "") > 5,
  },
};
function matches(row: Sample) {
  const { query, preset, facet } = state.value;
  if (preset) {
    const test = ownValue(ownValue(presets, props.kind) ?? {}, preset);
    if (!test?.(row)) return false;
  }
  const haystack = [row.id, ...Object.values(row.fields)]
    .join(" ")
    .toLowerCase();
  return (
    query
      .trim()
      .toLowerCase()
      .split(/\s+/)
      .every((word) => haystack.includes(word)) &&
    Object.entries(facet).every(
      ([k, v]) => !v.length || v.includes(ownValue(row.fields, k) ?? ""),
    )
  );
}
const visible = computed(() => {
  const found = rows.filter(matches);
  const group = state.value.group;
  return group
    ? found.sort((a, b) =>
        (ownValue(a.fields, group) ?? "").localeCompare(
          ownValue(b.fields, group) ?? "",
        ),
      )
    : found;
});
const selected = computed(
  () => visible.value.find((r) => r.id === hovered.value) || visible.value[0],
);
function reset() {
  state.value = blank();
}
function save() {
  const copy = structuredClone(toRaw(state.value));
  if (
    !saved.value.some((item) => JSON.stringify(item) === JSON.stringify(copy))
  )
    saved.value.push(copy);
}
function restore(item: ReturnType<typeof blank>) {
  state.value = structuredClone(toRaw(item));
}
function toggle(key: string, value: string) {
  if (!facets.has(key)) return;
  const picked = ownValue(state.value.facet, key) ?? [];
  const next = picked.includes(value)
    ? picked.filter((item) => item !== value)
    : [...picked, value];
  state.value.facet = { ...state.value.facet, [key]: next };
}
function choices(key: string) {
  return [...new Set(rows.map((r) => ownValue(r.fields, key) ?? ""))];
}
watch(
  () => props.selectedId,
  (id) => {
    if (id) {
      hovered.value = id;
      if (!visible.value.some((r) => r.id === id)) {
        reset();
      }
    }
  },
  { immediate: true },
);
function move(event: KeyboardEvent, delta: number) {
  const current = event.currentTarget;
  if (!(current instanceof HTMLAnchorElement)) return;
  const sibling =
    delta > 0 ? current.nextElementSibling : current.previousElementSibling;
  if (sibling instanceof HTMLAnchorElement) sibling.focus();
}
const explanations: Record<string, string> = {
  active: "Available for recall when the scope and token budget allow it.",
  superseded: "A newer memory has replaced this one.",
  quarantined: "Held for review and excluded from recall.",
  merged: "Combined with another record to avoid duplicate recall.",
  archived: "Retained for history and excluded from active recall.",
  deleted: "Only the deletion marker remains.",
};
</script>
<template>
  <p v-if="!rows.length">
    No {{ label(kind).toLowerCase() }} in this sample for
    {{ agent?.fields.Agent }}.
  </p>
  <template v-else>
    <template v-if="kind === 'drift'"
      ><div class="charts">
        <TrendPlot metric="drift" />
        <article>
          <h2>Support Concierge · possible causes</h2>
          <p>
            Recall rose by 686 tokens per turn against the 30-day baseline.
            These changes coincide with the increase.
          </p>
          <a class="event" href="#agent-directive/support-concierge"
            >18 Nov · Directive v4 published →</a
          ><a class="event" href="#agent-memories/support-concierge"
            >12 new memories today →</a
          ><a class="event" href="#agent-config/support-concierge"
            >Model unchanged · gpt-4.1 →</a
          >
        </article>
      </div></template
    >
    <div v-if="kind === 'analytics'" class="charts">
      <TrendPlot metric="tokens" /><TrendPlot metric="latency" />
    </div>
    <div v-if="kind === 'audit-log'" class="summary-grid">
      <div v-for="action in choices('Outcome')" :key="action">
        <small>{{ action }}</small
        ><strong>{{
          rows.filter((r) => r.fields.Outcome === action).length
        }}</strong
        ><small>sample events</small>
      </div>
    </div>
    <div class="tools toolbar">
      <input
        v-model="state.query"
        type="search"
        :aria-label="'Search ' + kind"
        :placeholder="'Search ' + label(kind).toLowerCase() + ' by text or ID…'"
      >
      <button
        v-if="facets.size"
        :aria-pressed="filtersOpen"
        @click="filtersOpen = !filtersOpen"
      >
        Filters
        <span v-if="Object.values(state.facet).flat().length"
          >({{ Object.values(state.facet).flat().length }})</span
        >
      </button>
      <select v-if="facets.size" v-model="state.group" aria-label="Group by">
        <option value="">Group by · None</option>
        <option v-for="key in facets" :key="key" :value="key">
          Group by · {{ key }}
        </option>
      </select>
      <details class="pick">
        <summary>Columns ▾</summary>
        <div>
          <label v-for="key in columnKeys.slice(1)" :key="key"
            ><input v-model="columns" type="checkbox" :value="key" >{{
              key
            }}</label
          >
        </div>
      </details>
      <button @click="save">Save view</button>
      <button
        v-if="
          state.preset ||
          state.query ||
          state.group ||
          Object.values(state.facet).flat().length
        "
        @click="reset"
      >
        Clear all
      </button>
    </div>
    <div class="tools shortcuts">
      <button :aria-pressed="!state.preset" @click="reset">
        All {{ label(kind).toLowerCase() }}
      </button>
      <button
        v-for="(_, name) in presets[kind]"
        :key="name"
        :aria-pressed="state.preset === name"
        @click="state.preset = state.preset === name ? '' : String(name)"
      >
        {{ name }}
      </button>
      <template v-if="!primary && !presets[kind] && firstFacet"
        ><button
          v-for="value in choices(firstFacet).slice(0, 5)"
          :key="value"
          :aria-pressed="state.facet[firstFacet]?.includes(value) || false"
          @click="toggle(firstFacet, value)"
        >
          {{ value }}
        </button></template
      >
      <button v-for="(item, i) in saved" :key="i" @click="restore(item)">
        Saved {{ i + 1 }} ·
        {{
          item.query ||
          item.preset ||
          item.group ||
          Object.values(item.facet).flat().join(", ") ||
          "All"
        }}
      </button>
      <span class="push"
        >{{ visible.length }} of {{ rows.length }} samples</span
      >
    </div>
    <ActivityChart
      v-if="
        kind === 'explore' ||
        (kind === 'sessions' && (!agent || agent.id === 'support-concierge'))
      "
      :kind="kind"
      :agent="agent?.fields.Agent"
    />
    <div
      class="split records"
      :class="{ faceted: filtersOpen && facets.size }"
    >
      <article v-if="filtersOpen && facets.size" class="facets">
        <div class="tools">
          <b>Filters</b><button @click="reset">Clear</button>
        </div>
        <details v-for="key in facets" :key="key" open>
          <summary>{{ key }}</summary>
          <label v-for="value in choices(key)" :key="value"
            ><input
              type="checkbox"
              :checked="state.facet[key]?.includes(value)"
              @change="toggle(key, value)"
            ><span>{{ value }}</span
            ><small>{{
              rows.filter((r) => r.fields[key] === value).length
            }}</small></label
          >
        </details>
      </article>
      <template v-if="selected">
        <article
          class="listing"
          :class="{
            sessions: kind === 'sessions',
            memories: kind === 'memories',
            scoped: !!agent,
            custom: columns.join() !== defaults.join(),
          }"
          aria-label="Sample records"
          :style="{
            '--wide': 210 + 100 * (columns.length - 1) + 'px',
            '--cols':
              columns.length === 1
                ? '1fr'
                : 'minmax(0,2.4fr) repeat(' +
                  Math.max(1, columns.length - 1) +
                  ',minmax(0,1fr))',
          }"
        >
          <div class="list-title">
            {{ label(kind) }}
            <small>{{ visible.length }} matching samples</small>
          </div>
          <div class="line columns">
            <span v-for="col in columns" :key="col">{{ col }}</span>
          </div>
          <template v-for="(r, index) in visible" :key="r.id">
            <div
              v-if="
                state.group &&
                r.fields[state.group] !==
                  visible[index - 1]?.fields[state.group]
              "
              class="group-label"
            >
              {{ r.fields[state.group] }}
            </div>
            <a
              class="line"
              :href="link(kind, r, agent?.id)"
              :class="{ chosen: r === selected }"
              @mouseenter="hovered = r.id"
              @focus="hovered = r.id"
              @keydown.j.prevent="move($event, 1)"
              @keydown.k.prevent="move($event, -1)"
              @keydown.down.prevent="move($event, 1)"
              @keydown.up.prevent="move($event, -1)"
            >
              <span
                v-for="(col, i) in columns"
                :key="col"
                :data-label="col"
                :data-state="r.fields.Status"
                ><b v-if="!i">{{ r.fields[col] }}</b
                ><template
                  v-else-if="
                    [
                      'Status',
                      'State',
                      'Evidence',
                      'Category',
                      'Outcome',
                      'Severity',
                    ].includes(col)
                  "
                  ><span class="badge" :data-value="r.fields[col]">{{
                    r.fields[col]
                  }}</span></template
                ><template v-else
                  >{{ r.fields[col]
                  }}<meter
                    v-if="
                      col === 'Used' ||
                      col === 'Sessions, 24 h' ||
                      col === 'Spend'
                    "
                    :value="Number(r.fields[col]?.replace(/[$, %]/g, ''))"
                    :max="
                      col === 'Used'
                        ? 100
                        : Math.max(
                            ...rows.map((item) =>
                              Number(item.fields[col]?.replace(/[$, %]/g, '')),
                            ),
                          )
                    "
                    :aria-label="col" /></template
                ><small v-if="!i && (tabs[kind] || kind === 'deliveries')">{{
                  kind === "sessions"
                    ? r.fields["Last event"]
                    : ownValue(r.fields, "Tags") || r.fields.Model || r.id
                }}</small></span
              ></a
            ></template
          >
        </article>
        <article :key="selected.id" class="inspector" aria-label="Row details">
          <div class="preview-head">
            <b>Preview</b><small>J / K to move</small
            ><a v-if="tabs[kind]" :href="link(kind, selected, agent?.id)"
              >Open ↗</a
            >
          </div>
          <div v-if="selected.fields.Status" class="tools">
            <span class="badge" :data-value="selected.fields.Status">{{
              selected.fields.Status
            }}</span
            ><span v-if="selected.fields.Category" class="badge">{{
              selected.fields.Category
            }}</span>
          </div>
          <small>{{ label(kind) }} / {{ selected.id }}</small>
          <h2>{{ title(selected) }}</h2>
          <p v-if="kind === 'memories'">
            {{ explanations[selected.fields.Status!] }}
          </p>
          <template v-if="kind === 'memories'"
            ><small>{{ selected.fields.Tags }}</small
            ><MemoryContext :row="selected"
          /></template>
          <SessionContext v-else-if="kind === 'sessions'" :row="selected" />
          <FieldList
            v-else
            :fields="
              Object.fromEntries(Object.entries(selected.fields).slice(1))
            "
          />
          <template v-if="kind === 'audit-log' && !selected.fields.Request"
            ><h3>Related investigation</h3>
            <a
              class="related-link"
              :href="
                (
                  {
                    reveal: '#session-evidence/7c3f9e21',
                    export: '#memories',
                    policy: '#policies',
                    erasure: '#erasure-receipt',
                    login: '#login-states',
                  } as Record<string, string>
                )[selected.id]
              "
              >Inspect {{ selected.fields.Action }} context →</a
            ></template
          >
          <template v-if="kind === 'audit-log' && selected.fields.Request"
            ><h3>Events by this actor</h3>
            <a
              v-for="event in rows
                .filter(
                  (r) =>
                    r.fields.Actor === selected?.fields.Actor &&
                    r.id !== selected?.id,
                )
                .slice(0, 4)"
              :key="event.id"
              class="related-link"
              :href="'#audit-log/' + event.id"
              >{{ event.fields.Action }} · {{ event.fields.When }}</a
            ><button
              @click="
                reset();
                state.query = selected.fields.Actor!;
              "
            >
              Filter by actor
            </button></template
          >
          <template v-if="['analytics', 'budgets'].includes(kind)"
            ><h3>Related records</h3>
            <a class="related-link" :href="'#agent-detail/' + selected.id"
              >Agent behavior →</a
            ><a class="related-link" :href="'#agent-sessions/' + selected.id"
              >Inspect sessions →</a
            ></template
          >
          <template v-if="kind === 'providers'"
            ><h3>Configured agents</h3>
            <a
              v-for="item in related('agents').filter((a) =>
                selected?.fields['Provider and model']?.includes(
                  a.fields.Model!,
                ),
              )"
              :key="item.id"
              class="related-link"
              :href="'#agent-config/' + item.id"
              >{{ title(item) }} →</a
            ></template
          >
          <template v-if="kind === 'mcp-tools'"
            ><h3>Sessions using this tool</h3>
            <a
              v-for="item in related('sessions').filter((s) =>
                s.fields.Tools?.split(' ').includes(
                  selected!.id.replaceAll('-', '_'),
                ),
              )"
              :key="item.id"
              class="related-link"
              :href="link('sessions', item)"
              >{{ title(item) }} →</a
            ></template
          >
          <template v-if="kind === 'agents'"
            ><h3>Recent sessions</h3>
            <a
              v-for="session in related(
                'sessions',
                selected.fields.Agent,
              ).slice(0, 3)"
              :key="session.id"
              :href="link('sessions', session, selected.id)"
              class="related-link"
              >{{ title(session)
              }}<small
                >{{ session.fields.When }} · {{ session.fields.Status }}</small
              ></a
            ><a class="related-link" :href="'#agent-memories/' + selected.id"
              >Browse agent memories →</a
            ></template
          >
          <template v-if="kind === 'explore'"
            ><h3>Run summary</h3>
            <p>
              {{ selected.fields.Agent }} recalled
              {{ selected.fields.Recall }} memories and made
              {{ selected.fields.Tools }} tool calls in
              {{ selected.fields.Duration }}.
            </p>
            <a
              v-if="selected.id === 'c41d09aa'"
              class="related-link"
              href="#session-conversation/5e1a7c39/turn-4"
              >Investigate model timeout →</a
            ></template
          >
          <a v-if="kind === 'evidence'" href="#erasure-receipt"
            >View erasure receipt →</a
          >
          <a
            v-if="kind === 'deliveries' && selected.id === '5e1a7c39'"
            href="#session-evidence/5e1a7c39"
            >Inspect session evidence →</a
          >
        </article>
      </template>
      <article v-else>
        No matching samples. <button @click="reset">Clear filters</button>
      </article>
    </div>
  </template>
</template>
