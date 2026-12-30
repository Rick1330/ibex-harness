<script setup lang="ts">
import { definePageMeta, useAppConfig, useHead, useSeoMeta } from "#imports";
import { releasePage, statusPage, quick, socials } from "../data/navigation";
definePageMeta({layout:false})
useSeoMeta({title:"Memory and context for AI agents",description:"Self-hosted, tenant-scoped memory for OpenAI-compatible agents. Explore a sample request or start a local proxy."})
useHead({bodyAttrs:{class:"landing-page"}})
const { release } = useAppConfig().showcase;
const releaseLink =
  releasePage + "#release-" + release.version.replaceAll(".", "-");
defineOptions({ name: "IndexPage" });
</script>
<template>
  <div class="marketing">
    <main id="page-home">
      <section class="summit" aria-labelledby="intro-title">
        <div class="intro">
        <NuxtLink class="release-link" :to="releaseLink">
          <b>v{{ release.version }}</b> Release notes ↗
        </NuxtLink>
        <h1 id="intro-title">Agent memory,<br>scoped to each tenant.</h1>
        <p>Give agents memory across sessions. Follow a fact from the conversation that created it to the model request that used it.</p>
        <div class="actions">
          <a class="primary" href="#quickstart">Run locally →</a>
          <a href="#tour">Explore the Console ↓</a>
        </div>

        </div>
        <MemoryPreview />
      </section>
      <ConsoleTour />
      <div id="proof" class="ledger">
        <NuxtLink :to="statusPage"><strong>Evidence ledger ↗</strong></NuxtLink>
        <NuxtLink :to="statusPage">Auth &amp; proxy <b>Implemented locally</b></NuxtLink>
        <NuxtLink :to="statusPage">Context assembly <b>Provisional</b></NuxtLink>
        <NuxtLink :to="releaseLink"
          >Latest release · v{{ release.version }}
          <b>{{ release.date }} ↗</b></NuxtLink>
      </div>
      <div id="how-it-works"><RequestPath /></div>
      <ContextDemo />
      <BenchmarkPanel />
      <div id="drop-in"><QuickExample /></div>
      <section class="closing">
        <h2>Questions before you start?</h2>
        <div class="actions">
          <NuxtLink class="primary" :to="quick">Setup guide ↗</NuxtLink><a :href="socials.Discord">
            <SocialMark name="Discord" />Ask the community ↗</a
          >
        </div>
      </section>
    </main>
  </div>
</template>

<style scoped>
#page-home {
  --section-heading: clamp(29px, 2.9vw, 42px);
  --section-space: clamp(36px, 4vw, 64px);
}
#page-home :is(.closing, .bench) { padding-block: var(--section-space) }
#page-home :is(.closing, .bench) h2 { font-size: var(--section-heading) }
.summit { text-align:center; padding-top:clamp(32px,3.5vw,54px); border-bottom:1px solid var(--line) }
.summit h1 { font-size:clamp(44px,4.65vw,66px); line-height:1.05; font-weight:560; letter-spacing:-.06em; margin:18px 0 }
.summit p { font-size:clamp(16px,1.28vw,18px); max-width:55ch; margin:0 auto; line-height:1.45; color:var(--muted) }
.summit .actions { display:flex; justify-content:center; flex-wrap:wrap; gap:12px; margin:24px 0 4px }
.summit .actions a { padding:10px 16px; font-size:16px }
@media (max-width:760px) {
  .summit h1 { font-size:clamp(32px,8.2vw,46px) }
  .summit .actions a { font-size:14px; padding:10px }
  .summit .actions { margin-bottom:24px }
}
</style>
