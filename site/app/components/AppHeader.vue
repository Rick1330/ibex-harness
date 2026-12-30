<script setup lang="ts">
import { onMounted, useRoute, useColorMode, useHead, useState, watch } from "#imports";
const route = useRoute();
const theme = useState("theme", () => "light");
const color = useColorMode();
onMounted(() => {
  watch(
    theme,
    (value) => {
      color.preference = value;
    },
    { immediate: true },
  );
  watch(
    () => color.preference,
    (value) => {
      if (value === "light" || value === "dark") theme.value = value;
    },
  );
});
useHead(() => ({ htmlAttrs: { "data-theme": theme.value } }));
</script>
<template>
  <BrowserPreferences />
  <div
    v-if="route.path.replace(/\/$/, '') !== '/demo'"
    class="marketing site-top"
  >
    <SiteHeader />
  </div>
</template>
<style scoped>
.site-top {
  position: sticky;
  top: 0;
  z-index: 40;
}
</style>
