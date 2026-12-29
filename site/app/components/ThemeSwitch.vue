<script setup lang="ts">
import { computed, useState } from "#imports";
const theme = useState<string>("theme");
const target = computed(() => (theme.value === "dark" ? "light" : "dark"));
function toggle() {
  theme.value = target.value;
}
</script>
<template>
  <button
    id="theme"
    type="button"
    :title="'Switch to ' + target + ' mode'"
    :aria-label="'Switch to ' + target + ' mode'"
    @click="toggle"
  >
    <svg
      viewBox="0 0 24 24"
      width="19"
      height="19"
      stroke="currentColor"
      stroke-width="1.7"
      stroke-linecap="round"
      fill="none"
      aria-hidden="true"
    >
      <template v-if="theme === 'dark'">
        <circle cx="12" cy="12" r="4" />
        <path
          d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19"
        />
      </template>
      <path v-else d="M21 14A9.5 9.5 0 0 1 10 3a9.5 9.5 0 1 0 11 11Z" />
    </svg>
  </button>
</template>
<style scoped>
#theme {
  display: inline-grid;
  place-items: center;
  background: transparent;
  min-width: 36px;
  width: 36px;
  min-height: 36px;
  height: 36px;
  border-radius: 7px;
  padding: 0;
}
#theme:hover {
  background: color-mix(in srgb, currentColor 9%, transparent);
}
</style>
