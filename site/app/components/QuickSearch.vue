<script setup lang="ts">
import { searchShortcut } from '../utils/siteInteractions'
import { computed, onMounted, onUnmounted, ref } from "#imports";
const { items, placeholder } = defineProps<{
  items: { name: string; href: string }[];
  placeholder: string;
}>();
const dialog = ref<HTMLDialogElement>();
const ready = ref(false);
const query = ref("");
const showing = ref(false);
const filtered = computed(() =>
  items.filter((item) =>
    item.name.toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
);
function open() {
  query.value = "";
  showing.value = true;
  dialog.value?.showModal();
}
function keys(e: KeyboardEvent) {
  if (searchShortcut(e)) {
    e.preventDefault();
    open();
  }
}
onMounted(() => { window.addEventListener("keydown", keys); ready.value = true; });
onUnmounted(() => { window.removeEventListener("keydown", keys); });
</script>
<template>
  <button :data-search-ready="ready" class="find" :aria-label="placeholder" @click="open">
    <svg
      width="17"
      height="17"
      viewBox="0 0 24 24"
      stroke="currentColor"
      fill="none"
      stroke-width="2"
      aria-hidden="true"
    >
      <circle cx="10.5" cy="10.5" r="7" />
      <path d="m16 16 5 5" /></svg
    ><span>Search</span><kbd>Ctrl K</kbd>
  </button>
  <dialog
    ref="dialog"
    :aria-label="placeholder"
    @close="showing = false"
    @click.self="dialog?.close()"
    @keydown.esc="dialog?.close()"
  >
    <div>
      <div class="query">
        <input
          v-model="query"
          autofocus
          type="search"
          :placeholder="placeholder"
          :aria-label="placeholder"
          @keydown.enter.prevent="dialog?.querySelector('a')?.click()"
        ><button @click="dialog?.close()">Esc</button>
      </div>
      <div v-if="showing" class="results">
        <NuxtLink
          v-for="item in filtered"
          :key="item.name + item.href"
          :to="item.href"
          :external="item.href.startsWith('#') || item.href.startsWith('/demo/')"
          @click="dialog?.close()"
          >{{ item.name }} <span>↗</span></NuxtLink
        >
        <p v-if="!filtered.length">No matches. Try a shorter search.</p>
      </div>
    </div>
  </dialog>
</template>
<style scoped>
.find,
.query,
.results a {
  display: flex;
  align-items: center;
  gap: 9px;
}
.find {
  font-size: 13px;
  color: var(--ix-fg-2, var(--muted));
  min-height: 36px;
  border: 1px solid var(--ix-line, var(--line));
  border-radius: 7px;
  padding: 0 10px;
}
kbd {
  font-size: 11px;
  border: 1px solid var(--ix-line, var(--line));
  border-radius: 4px;
  padding: 1px 4px;
}
dialog {
  padding: 0;
  margin: 12vh auto 0;
  width: min(92vw, 560px);
  border-radius: 12px;
  background: var(--ix-surface, var(--panel));
  color: inherit;
  border: 1px solid var(--ix-line, var(--line));
  box-shadow: 0 20px 80px rgb(0 0 0 / 22%);
}
dialog::backdrop {
  background: rgb(12 15 16 / 52%);
  backdrop-filter: blur(4px);
}
.query {
  padding: 14px;
  border-bottom: 1px solid var(--ix-line, var(--line));
}
.query input {
  background: none;
  color: inherit;
  font: inherit;
  border: none;
  width: 100%;
  padding: 10px;
}
.results {
  max-height: 55vh;
  overflow: auto;
  padding: 10px;
}
.results a {
  padding: 12px;
  border-radius: 6px;
  font-size: 15px;
  justify-content: space-between;
}
.results a:hover,
.results a:focus {
  background: var(--ix-raised, var(--paper));
}
@media (max-width: 1300px) {
  .find kbd {
    display: none;
  }
}
@media (max-width: 1150px) {
  .find span {
    display: none;
  }
  .find {
    border: none;
    padding: 0;
    justify-content: center;
    width: 34px;
  }
}
</style>
