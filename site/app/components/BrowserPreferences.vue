<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, useState, watch } from "#imports";
const open = useState("preferencesOpen", () => false);
const theme = useState("theme", () => "light");
const compact = useState("compact", () => false);
const remember = ref(false);
const decided = ref(false);
const warning = ref("");
const panel = ref<HTMLElement>();
function load() {
  try {
    const choice = localStorage.getItem("ibex-preferences");
    warning.value = "";
    remember.value = choice === "allow";
    decided.value = remember.value || choice === "decline";
    open.value = !decided.value;
    if (remember.value) {
      const saved = localStorage.getItem("ibex-theme");
      if (saved === "light" || saved === "dark") theme.value = saved;
      compact.value = localStorage.getItem("ibex-density") === "compact";
    }
  } catch {
    open.value = true;
    warning.value =
      "Browser storage is unavailable. Your choice will last for this visit.";
  }
}
function persist(action: () => void) {
  try {
    action();
    warning.value = "";
  } catch {
    remember.value = false;
    open.value = true;
    warning.value = "Your browser blocked saving. Changes apply to this visit only.";
  }
}
function save(key: string, value: string) {
  if (!remember.value) return;
  persist(() => {
    if (localStorage.getItem("ibex-preferences") === "allow")
      localStorage.setItem(key, value);
  });
}
function density() {
  return compact.value ? "compact" : "comfortable";
}
function choose(allow: boolean) {
  decided.value = true;
  remember.value = allow;
  persist(() => {
    if (allow) {
      localStorage.setItem("ibex-theme", theme.value);
      localStorage.setItem("ibex-density", density());
    } else {
      localStorage.removeItem("ibex-theme");
      localStorage.removeItem("ibex-density");
    }
    localStorage.setItem("ibex-preferences", allow ? "allow" : "decline");
    open.value = false;
  });
}
function syncChoice(e: StorageEvent) {
  if (!e.key || e.key === "ibex-preferences") load();
}
onUnmounted(() => { window.removeEventListener("storage", syncChoice); });
onMounted(() => {
  theme.value = matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
  load();
  window.addEventListener("storage", syncChoice);
  watch(theme, (value) => { save("ibex-theme", value); });
  watch(compact, () => { save("ibex-density", density()); });
  let opener: HTMLElement | undefined;
  watch(open, async (visible) => {
    if (visible) {
      const active = document.activeElement;
      if (active instanceof HTMLElement && active !== document.body) opener = active;
      await nextTick();
      panel.value?.focus();
    } else {
      await nextTick();
      if (opener?.isConnected) opener.focus();
      opener = undefined;
    }
  });
});
</script>
<template>
  <aside
    v-if="open"
    ref="panel"
    tabindex="-1"
    aria-labelledby="preference-heading"
    class="preference-panel"
  >
    <strong id="preference-heading">Remember your display settings?</strong>
    <p>
      Allow this browser to save your theme and Console row density for future
      visits. We use no tracking cookies or third-party analytics.
    </p>
    <p v-if="decided && !warning">
      Saving is currently {{ remember ? "on" : "off" }}.
    </p>
    <details>
      <summary>How storage works</summary>
      <p>
        We keep your choice in local storage so we can skip this question next
        time. Declining removes saved IBEX display settings. Docus also stores the current tab’s appearance, empty assistant state and cached public search content. You can change your
        choice in the site footer. Clearing site data resets it.
      </p>
      <p>
        The server may log your IP address and the page you request. External
        sites have their own privacy practices.
      </p>
    </details>
    <output v-if="warning">{{ warning }}</output>
    <button v-if="warning" @click="open = false">Continue for this visit</button>
    <div>
      <button id="decline-settings" @click="choose(false)">Don’t save</button
      ><button id="allow-settings" @click="choose(true)">Save settings</button>
    </div>
  </aside>
</template>
<style scoped>
.preference-panel {
  box-sizing: border-box;
  position: fixed;
  z-index: 50;
  bottom: 16px;
  right: 16px;
  width: min(392px, calc(100vw - 32px));
  max-height: calc(100dvh - 32px);
  overflow: auto;
  padding: 21px 22px;
  background: var(--panel);
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: 10px;
  box-shadow: 0 10px 42px #0002;
  font:
    14px/1.5 "Geist Variable",
    sans-serif;
}
strong {
  font-size: 17px;
  letter-spacing: -0.025em;
  font-weight: 610;
}
p {
  margin: 8px 0;
  color: var(--muted);
}
summary {
  cursor: pointer;
  font-size: 13px;
  font-weight: 520;
}
div {
  display: flex;
  gap: 10px;
  margin-top: 18px;
}
button {
  font: inherit;
  font-weight: 560;
  cursor: pointer;
  flex: 1;
  background: var(--paper);
  border: 1px solid var(--line);
  color: inherit;
  border-radius: 5px;
  min-height: 44px;
}
button:hover {
  border-color: var(--ink);
}
:focus-visible {
  outline: 2px solid var(--signal);
  outline-offset: 2px;
}
</style>
