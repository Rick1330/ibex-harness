<script setup lang="ts">
import {
  computed,
  onMounted,
  onUnmounted,
  ref,
  useRoute,
  useState,
  watch,
} from "#imports";
import {
  destinations,
  docs,
  product,
  releasePage,
  repo,
} from "../data/navigation";
const route = useRoute();
const ready = useState("contentSearchReady", () => false);
const contentSearch = computed(() =>
  /^\/(docs|blog|benchmarks|releases)(\/|$)/.test(route.path),
);
const open = ref(false);
const expanded = ref(false);
const menu = ref<HTMLButtonElement>();
const toggle = ref<HTMLButtonElement>();
const header = ref<HTMLElement>();
function dismissMenus() {
  open.value = false;
  expanded.value = false;
}
watch(() => route.fullPath, dismissMenus);
function onHeaderClick(event: MouseEvent) {
  if (event.target instanceof Element && event.target.closest("a")) {
    dismissMenus();
  }
}
function close() {
  if (expanded.value) {
    expanded.value = false;
    toggle.value?.focus();
    return;
  }
  open.value = false;
  menu.value?.focus();
}
function outside(e: Event) {
  if (!header.value?.contains(e.target as Node)) {
    dismissMenus();
  }
}
onMounted(() => {
  document.addEventListener("pointerdown", outside);
});
onUnmounted(() => {
  document.removeEventListener("pointerdown", outside);
});
</script>
<template>
  <header ref="header" @click="onHeaderClick" @keydown.esc="close">
    <NuxtLink class="brand" to="/"><i />IBEX Harness</NuxtLink>
    <nav id="links" :class="{ open }" aria-label="Main">
      <div
        class="product-menu"
        @focusout="
          !($event.currentTarget as HTMLElement).contains(
            $event.relatedTarget as Node,
          ) && (expanded = false)
        "
      >
        <button
          ref="toggle"
          aria-controls="products"
          :aria-expanded="expanded"
          @click="expanded = !expanded"
        >
          Product
          <svg
            width="13"
            height="10"
            viewBox="0 0 14 10"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            aria-hidden="true"
          >
            <path d="M2 2l5 5 5-5" />
          </svg>
        </button>
        <div v-show="expanded" id="products">
          <div>
            <NuxtLink v-for="(href, name) in product" :key="href" :to="href"
              >{{ name }} <span>→</span></NuxtLink
            >
          </div>
          <NuxtLink
            class="tour-link"
            to="/#tour"
          >
            <svg
              viewBox="0 0 250 84"
              aria-hidden="true"
              fill="none"
              stroke="currentColor"
            >
              <path
                d="M18 17h36q12 0 12 12v1q0 12 12 12h18M18 42h78M18 67h36q12 0 12-12v-1q0-12 12-12"
                stroke-dasharray="3 3"
              />
              <path d="M155 42h34m-7-6 7 6-7 6" />
              <g fill="var(--panel)">
                <circle
                  v-for="y in [17, 42, 67]"
                  :key="y"
                  cx="14"
                  :cy="y"
                  r="5"
                />
                <rect x="193" y="21" width="50" height="42" rx="5" />
                <path d="M202 32h30m-30 10h18m-18 10h26" />
              </g>
              <g fill="var(--panel)" stroke="var(--signal)" stroke-width="1.6">
                <path
                  v-for="y in [20, 10, 0]"
                  :key="y"
                  :transform="'translate(0 ' + y + ')'"
                  d="M93 32l32-16 32 16-32 16Z"
                />
              </g>
            </svg>
            <strong>Console tour ↗</strong>
            <span>Explore sessions, memory lineage and traces.</span></NuxtLink
          >
        </div>
      </div>
      <details v-if="route.path.startsWith('/docs')" class="mobile docs-menu">
        <summary>Browse documentation</summary>
        <AppHeaderBody />
      </details>
      <NuxtLink :to="docs">Docs</NuxtLink><NuxtLink to="/blog">Blog</NuxtLink><NuxtLink :to="releasePage">Releases</NuxtLink
      ><NuxtLink to="/community">Community</NuxtLink>
      <a class="mobile" :href="repo">
        <SocialMark name="GitHub" />GitHub ↗</a
      ><a class="mobile" href="/demo/#overview">Console demo →</a>
    </nav>
    <UContentSearchButton v-if="contentSearch" :data-search-ready="ready" aria-label="Search" label="Search" :collapsed="false" class="docs-find" />
    <QuickSearch v-else :items="destinations" placeholder="Search the site" />
    <a :href="repo" class="git" aria-label="IBEX Harness on GitHub">
      <SocialMark name="GitHub" /></a
    >
    <ThemeSwitch />
    <a class="demo" href="/demo/#overview">Console demo →</a>
    <button
      id="menu"
      ref="menu"
      :aria-expanded="open"
      aria-controls="links"
      @click="
        open = !open;
        expanded = false;
      "
    >
      {{ open ? "Close" : "Menu" }}
    </button>
  </header>
</template>

<style scoped>
.marketing header {
  height: 70px;
  border: 0;
  width: min(92%, 1280px);
}
.marketing header :deep(.docs-find) { padding: 0 10px; min-height: 36px; justify-content: center; }
.marketing header .brand { margin-right: clamp(8px, 2.3vw, 38px); white-space: nowrap; }
@media (min-width: 961px) {
.marketing header .git {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 40px;
  white-space: nowrap;
}
}
.marketing header .demo { white-space: nowrap; border-radius: 7px; }
@media (max-width: 1110px) and (min-width: 961px) {
  .marketing header { gap: 10px; width: 96%; }
  .marketing header nav { gap: 13px; }
  .marketing header .brand { margin-right: 0; font-size: 18px; }
}
@media (max-width: 960px) {
  .marketing header :deep(.docs-find [data-slot="label"]), .marketing header :deep(.docs-find [data-slot="trailing"]) { display: none; }
  .marketing header { height: auto; min-height: 62px; }
  .marketing header .brand { margin-right: auto; }
}
.docs-menu summary {
  cursor: pointer;
  padding-block: 12px;
}
@media (max-width: 960px) {
  .docs-menu[open] {
    display: block;
  }
}

.marketing #products .tour-link {
  display: grid;
  align-content: center;
  gap: 4px;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 5px;
}
.tour-link span {
  font-size: 13px;
  color: var(--muted);
  font-weight: 400;
}
.tour-link svg {
  width: 100%;
  margin-bottom: 6px;
}
@media (min-width: 961px) {
  .marketing #products {
    display: grid;
    grid-template-columns: 218px 244px;
    width: auto;
    gap: 8px;
  }
}
@media (max-width: 960px) {
  .tour-link svg {
    display: none;
  }
  .marketing header:has(.open) {
    max-height: 100dvh;
    overflow: auto;
  }
}
</style>
