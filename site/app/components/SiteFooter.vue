<script setup lang="ts">
import { onMounted, ref, useState } from "#imports";
import { sections, socials } from "../data/navigation";
const hydrated = ref(false);
onMounted(() => {
  hydrated.value = true;
});
const open = useState("preferencesOpen", () => false);
</script>
<template>
  <footer class="footer">
    <div class="strip">
      <NuxtLink class="brand" to="/"><i />IBEX Harness</NuxtLink>
      <nav class="networks" aria-label="Community channels">
        <a
          v-for="(href, name) in socials"
          :key="href"
          :href="href"
          :aria-label="name"
          :title="name"
          ><SocialMark :name="name"
        /></a>
      </nav>
    </div>
    <div v-for="(group, heading) in sections" :key="heading">
      <strong>{{ heading }}</strong>
      <NuxtLink v-for="(href, name) in group" :key="href" :to="href" :external="href === '/demo/#overview'">{{ name }}</NuxtLink>
    </div>
    <div class="privacy">
      <button :disabled="!hydrated" @click="open = true">
        Privacy &amp; browser storage</button
      ><span>IBEX Harness · Apache-2.0</span>
    </div>
  </footer>
</template>
<style scoped>
.strip,
.privacy {
  grid-column: 1/-1;
  border-block: 1px solid var(--line);
  padding: 18px 0;
}
.strip,
.networks,
.footer .networks a {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
}
.footer .strip a {
  margin-bottom: 0;
}
.footer .networks a {
  justify-content: center;
  width: 44px;
  height: 44px;
}
.networks :deep(svg) {
  width: 20px;
  height: 20px;
  margin: 0;
}
.privacy {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding-block: 6px;
}
.privacy button {
  font-weight: 540;
}
</style>
