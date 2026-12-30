<script setup lang="ts">
import {
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  ref,
  useState,
  watch,
} from "#imports";
import {
  auth,
  navigation,
  tabs,
  tables,
  label,
  title,
  related,
  link,
} from "../data/console";
const searchItems = [
  ...navigation.flatMap((group) =>
    group.items.map((item) => ({
      name: label(item.key),
      href: "#" + item.key,
    })),
  ),
  ...Object.keys(tables).flatMap((key) =>
    related(key).map((r) => ({
      name: label(key) + " / " + title(r) + " · " + r.id,
      href: link(key, r),
    })),
  ),
];
const hash = ref(location.hash);

const menu = ref(false);
const operations = ref(false);
const previewKeys = new Set(
  navigation
    .filter((g) => g.title === "Operations preview")
    .flatMap((g) => g.items.map((i) => i.key)),
);

const preferencesOpen = useState("preferencesOpen", () => false);
const compact = useState("compact", () => false);
const path = computed(() => hash.value.slice(1).split("/"));
const pages = new Set([
  ...navigation.flatMap((g) => g.items.map((i) => i.key)),
  ...auth,
  ...Object.values(tabs).flat(),
  "deliveries",
  "erasure-receipt",
]);
const page = computed(() => {
  const key = path.value[0] ?? "";
  return pages.has(key) ? key : "overview";
});
const section = computed(
  () =>
    Object.entries(tabs).find(([, children]) =>
      children.includes(page.value),
    )?.[0] || page.value,
);
const targetTurn = computed(() =>
  page.value === "session-conversation" &&
  /^turn-[1-9]$/.test(path.value[2] || "")
    ? Number(path.value[2]?.slice(5))
    : 0,
);
const origin = computed(() => (targetTurn.value ? "" : path.value[2] || ""));
const parent = computed(() =>
  related("agents").find((a) => a.id === origin.value),
);
const active = computed(() => {
  if (parent.value) return "agents";
  if (page.value === "coverage" || auth.includes(page.value)) return "settings";
  if (["deliveries", "erasure-receipt"].includes(page.value)) return "evidence";
  return section.value;
});
const rows = computed(() => related(section.value, parent.value?.fields.Agent));
const index = computed(() =>
  path.value[1] ? rows.value.findIndex((a) => a.id === path.value[1]) : 0,
);
const row = computed(() => rows.value[index.value]);
const detail = computed(() => section.value !== page.value);
const back = computed(() =>
  parent.value
    ? "#agent-" + section.value + "/" + origin.value
    : "#" + section.value,
);
const child = computed(() => {
  if (page.value === "agent-sessions") return "sessions";
  return page.value === "agent-memories" ? "memories" : "";
});
watch(
  active,
  (id) => {
    if (previewKeys.has(id)) operations.value = true;
  },
  { immediate: true },
);
const heading = ref<HTMLElement>();
const selectedListRow = computed(() => path.value[1] && !detail.value);
function change() {
  hash.value = location.hash;
  menu.value = false;
  nextTick(() => {
    if (selectedListRow.value && matchMedia("(max-width:720px)").matches) {
      document.querySelector(".inspector")?.scrollIntoView({ block: "center" });
      return;
    }
    heading.value?.focus({ preventScroll: true });
    const target =
      targetTurn.value &&
      document.getElementById("turn-" + (targetTurn.value - 1));
    if (target) target.focus();
    else window.scrollTo(0, 0);
  });
}
onMounted(() => {
  change();
  window.addEventListener("hashchange", change);
});
onUnmounted(() => {
  window.removeEventListener("hashchange", change);
});
</script>
<template>
  <div class="console" :class="{ compact }" @keydown.esc="menu = false">
    <ConsoleIcons />
    <div class="workspace">
      <aside class="rail" :class="{ visible: menu }">
        <a class="logo" href="#overview" @click="menu = false"
          ><i /><span>IBEX Harness<small>Console</small></span></a
        >
        <nav v-for="group in navigation" :key="group.title">
          <button
            v-if="group.title === 'Operations preview'"
            class="op-toggle"
            :aria-expanded="operations"
            @click.stop="operations = !operations"
          >
            Operations preview {{ operations ? "−" : "+" }}
          </button>
          <small v-else>{{ group.title }}</small>
          <template v-if="group.title !== 'Operations preview' || operations">
            <a
              v-for="item in group.items.filter((i) => i.key !== 'coverage')"
              :key="item.key"
              :href="'#' + item.key"
              :aria-current="active === item.key ? 'page' : undefined"
              @click="menu = false"
              ><svg aria-hidden="true"><use :href="'#i-' + item.icon" /></svg
              >{{ label(item.key) }}</a
            >
          </template>
        </nav>
        <div class="reference-links">
          <a href="/docs">Docs ↗</a
          ><a href="/docs/architecture/status-and-evidence"
            >Status &amp; evidence ↗</a
          >
        </div>
      </aside>
      <main>
        <header class="crumb">
          <button
            class="mobile"
            aria-label="Toggle Console navigation"
            :aria-expanded="menu"
            @click="menu = !menu"
          >
            ☰
          </button>
          <div class="trail">
            <a :href="'#' + active">{{ label(active) }}</a
            ><template v-if="parent">
              / <a :href="back">{{ title(parent) }}</a></template
            ><span v-if="detail"> / {{ label(page) }}</span>
          </div>
          <span class="sample">Illustrative demo · sample data</span>
          <QuickSearch
            :items="searchItems"
            placeholder="Search Console samples"
          />
          <a class="tenant" href="#settings"><b>H</b> Helio Commerce</a>
          <ThemeSwitch />
          <NuxtLink
            class="exit"
            to="/"
            title="Return to the IBEX Harness landing page"
            aria-label="Exit Console"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M10 4H4v16h6m4-13 5 5-5 5M8 12h11" /></svg
            >Exit <span>Console</span></NuxtLink
          >
        </header>
        <section ref="heading" :data-screen="page" tabindex="-1" class="view">
          <OverviewPanel v-if="page === 'overview'" />
          <template v-else-if="detail && row && (!origin || parent)">
            <div class="tools">
              <a :href="back"
                >← {{ parent ? title(parent) : "" }} {{ label(section) }}</a
              ><span class="push">{{ index + 1 }} / {{ rows.length }}</span>
              <a v-if="index > 0" :href="link(page, rows[index - 1]!, origin)"
                >← Prev</a
              ><a
                v-if="index + 1 < rows.length"
                :href="link(page, rows[index + 1]!, origin)"
                >Next →</a
              >
            </div>
            <h1>
              {{ title(row) }}
              <small v-if="row.fields.Status" class="chip">{{
                row.fields.Status
              }}</small>
            </h1>
            <p>
              {{
                [
                  section === "agents" ? "" : row.fields.Agent,
                  row.id,
                  row.fields.User,
                  row.fields.Provider,
                  row.fields.Model,
                  row.fields.Turns ? row.fields.Turns + " turns" : "",
                  row.fields.Tokens ? row.fields.Tokens + " tokens" : "",
                  row.fields.Latency,
                ]
                  .filter(Boolean)
                  .join("  ·  ")
              }}
            </p>
            <nav v-if="(tabs[section]?.length || 0) > 1" class="tabs">
              <a
                v-for="item in tabs[section]"
                :key="item"
                :aria-current="item === page ? 'page' : undefined"
                :href="'#' + item + '/' + row.id + (origin ? '/' + origin : '')"
                >{{ label(item) }}
                <small v-if="item === 'agent-sessions'">{{
                  row.fields["Sessions, 24 h"]
                }}</small
                ><small v-else-if="item === 'agent-memories'">{{
                  row.fields.Memories
                }}</small
                ><small v-else-if="item === 'agent-directive'">{{
                  row.fields["Dir."]
                }}</small></a
              >
            </nav>
            <FixtureList
              v-if="child"
              :key="page + row.id"
              :kind="child"
              :agent="row"
            />
            <RecordDetail v-else :key="page + row.id + targetTurn" :page="page" :row="row" />
          </template>
          <template
            v-else-if="
              Object.hasOwn(tables, page) || page === 'erasure-receipt'
            "
          >
            <h1>
              {{ label(page) }}
              <small v-if="previewKeys.has(page)" class="chip"
                >Design preview</small
              >
            </h1>
            <p>{{ tables[page]?.description }}</p>
            <a v-if="page === 'coverage'" href="#settings">← Settings</a>
            <div
              v-if="tables[page]?.metrics"
              class="summary-grid"
              aria-label="Organization snapshot"
            >
              <div
                v-for="[name, value, note] in tables[page]?.metrics"
                :key="name"
              >
                <small>{{ name }}</small
                ><strong>{{ value }}</strong
                ><small>{{ note }}</small>
              </div>
            </div>
            <nav v-if="active === 'evidence'" class="tabs">
              <a
                v-for="item in ['evidence', 'deliveries', 'erasure-receipt']"
                :key="item"
                :href="'#' + item"
                :aria-current="page === item ? 'page' : undefined"
                >{{ label(item) }}</a
              >
            </nav>
            <article v-if="page === 'erasure-receipt'">
              <h2>Receipt 7a31… · u_22be…c4</h2>
              <p>
                Postgres deleted 14 memories and 3 sessions. The vector index
                removed 14 vectors.
              </p>
              <h3>ClickHouse · mutation timeout</h3>
              212 analytics rows remain pending after three attempts. The
              receipt stays open until all stores confirm deletion.
            </article>
            <FixtureList
              v-else
              :key="page"
              :kind="page"
              :selected-id="path[1]"
            />
          </template>
          <template v-else-if="active === 'settings'"
            ><h1>Settings</h1>
            <nav class="tabs">
              <a
                v-for="item in ['settings', 'coverage', ...auth]"
                :key="item"
                :href="'#' + item"
                :aria-current="page === item ? 'page' : undefined"
                >{{ item === "settings" ? "Organization" : label(item) }}</a
              >
            </nav>
            <article v-if="page === 'settings'">
              <h2>Helio Commerce · eu-central</h2>
              <p>Local read-only workspace · org_7Q2M9X…</p>
              <label
                ><input v-model="compact" type="checkbox" > Compact
                display</label
              >
              <p>
                Use the theme switch above to change appearance. Choose whether
                to remember both settings on this device.
              </p>
              <button @click="preferencesOpen = true">
                Privacy &amp; browser storage
              </button>
            </article>
            <AuthIllustration v-else :key="page" :page="page"
          /></template>
          <article v-else>
            <h1>Sample unavailable</h1>
            <a href="#overview">Back to Overview</a>
          </article>
        </section>
      </main>
    </div>
  </div>
</template>
<style src="../assets/console.css"></style>
