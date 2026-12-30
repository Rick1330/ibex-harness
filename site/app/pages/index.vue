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
        <a class="release-link" :href="releaseLink">
          <b>v{{ release.version }}</b> Release notes ↗
        </a>
        <h1 id="intro-title">Agent memory,<br>scoped to<br>each tenant.</h1>
        <p>Give agents memory across sessions. Trace each preference from the original conversation to the request that used it.</p>
        <div class="actions">
          <a class="primary" href="#quickstart">Run locally →</a>
          <a href="#tour">Explore the Console ↓</a>
        </div>
        <div class="hero-meta">Self-hosted &nbsp; / &nbsp; Apache-2.0 &nbsp; / &nbsp; OpenAI-compatible</div>
        </div>
        <MemoryPreview />
      </section>
      <ConsoleTour />
      <div id="proof" class="ledger">
        <a :href="statusPage"><strong>Evidence ledger ↗</strong></a>
        <a :href="statusPage">Auth &amp; proxy <b>Implemented locally</b></a>
        <a :href="statusPage">Context assembly <b>Provisional</b></a>
        <a :href="releaseLink"
          >Latest release · v{{ release.version }}
          <b>{{ release.date }} ↗</b></a
        >
      </div>
      <div id="how-it-works"><RequestPath /></div>
      <ContextDemo />
      <BenchmarkPanel />
      <div id="drop-in"><QuickExample /></div>
      <section class="closing">
        <h2>Questions before you start?</h2>
        <div class="actions">
          <a class="primary" :href="quick">Setup guide ↗</a
          ><a :href="socials.Discord">
            <SocialMark name="Discord" />Ask the community ↗</a
          >
        </div>
      </section>
    </main>
  </div>
</template>

<style scoped>
.summit {
  display:grid;
  grid-template-columns: minmax(0,1fr) minmax(0,1.04fr);
  align-items:center;
  gap:6%;
  padding:clamp(52px,6vw,100px) 0;
  border-bottom:1px solid var(--line);
}
.summit h1 {
  font-weight:570;
  font-size:clamp(50px,5.8vw,86px);
  line-height:1.01;
  letter-spacing:-.065em;
  margin:24px 0;
}
.summit p { max-width:43ch; font-size:clamp(17px,1.4vw,21px); line-height:1.55 }
.summit .actions { display:flex; flex-wrap:wrap; margin-top:28px; gap:12px }
.summit .actions a { padding:13px 18px; font-size:16px }
@media (max-width:900px) {
  .summit { grid-template-columns:minmax(0,1fr); gap:36px; padding:38px 0 }
  .summit h1 { font-size:clamp(38px,10.9vw,70px) }
  .summit .actions a { padding:11px 12px; font-size:14px }
}
</style>
