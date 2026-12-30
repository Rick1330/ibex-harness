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
      <div class="hero">
        <section>
          <a class="release-link" :href="releaseLink"
            ><b>v{{ release.version }}</b> Release notes <span>↗</span></a
          >
          <h1>Agent memory,<br >scoped to<br >each <em>tenant</em>.</h1>
          <p>
            Give agents context across sessions. The IBEX proxy checks who’s
            calling, retrieves relevant memories and fits them into the model
            request.
          </p>
          <div class="actions">
            <a class="primary" href="#quickstart">Run locally →</a>
            <a href="/demo/#overview">Console demo ↗</a>
          </div>
          <div class="hero-meta">
            Self-hosted &nbsp; / &nbsp; Apache-2.0 &nbsp; / &nbsp;
            OpenAI-compatible
          </div>
        </section>
        <figure>
          <div class="cutaway">
            <svg
              viewBox="0 0 580 486"
              role="img"
              aria-label="Only memories within tenant scope and the context budget join the model request."
            >
              <defs>
                <pattern
                  id="dots"
                  width="16"
                  height="16"
                  patternUnits="userSpaceOnUse"
                >
                  <circle
                    r="1"
                    cx="1"
                    cy="1"
                    fill="var(--muted)"
                    opacity=".28"
                  />
                </pattern>
                <pattern
                  id="hatch"
                  width="6"
                  height="6"
                  patternUnits="userSpaceOnUse"
                >
                  <path d="M0 6 6 0" stroke="currentColor" opacity=".4" />
                </pattern>
                <g id="plate" stroke="currentColor" stroke-linejoin="round">
                  <path
                    fill="var(--paper)"
                    d="M94 0 285 -91 476 0V11L285 102 94 11Z"
                  />
                  <path
                    fill="url(#hatch)"
                    d="M94 0 285 91 476 0V11L285 102 94 11Z"
                  />
                  <path fill="var(--panel)" d="M94 0 285 -91 476 0 285 91Z" />
                  <path fill="none" d="M285 91v11" />
                </g>
                <g id="strip">
                  <path d="M0 0h154v21H0Z" />
                  <path
                    d="M9 6h55m-55 8h105"
                    stroke="var(--paper)"
                    stroke-width="2"
                  />
                </g>
              </defs>
              <path fill="url(#dots)" d="M0 0H580V486H0Z" />
              <path
                stroke="currentColor"
                d="M0 8h16M8 0v16m556 -8h16m-8 -8v16M0 478h16m-8 -8v16m556 -8h16m-8 -8v16"
              />
              <path
                stroke="currentColor"
                opacity=".55"
                stroke-dasharray="4 5"
                d="M94 123v220m191-310v410m191-320v220"
              />
              <g class="layer">
                <use href="#plate" y="352" />
                <use href="#plate" y="343" />
                <use href="#plate" y="334" />
                <g
                  transform="matrix(.94 .45 -.94 .45 285 258)"
                  fill="currentColor"
                >
                  <use href="#strip" />
                  <use href="#strip" y="33" />
                  <use href="#strip" y="66" />
                  <use href="#strip" y="99" />
                  <use href="#strip" y="132" />
                </g>
              </g>
              <g class="layer">
                <use href="#plate" y="228" />
                <g
                  transform="matrix(.94 .45 -.94 .45 285 152)"
                  fill="var(--signal)"
                >
                  <use href="#strip" />
                  <use href="#strip" y="33" />
                  <use href="#strip" y="66" />
                  <path
                    d="M0 99h154v54H0Z"
                    fill="url(#hatch)"
                    stroke="currentColor"
                    stroke-dasharray="4 3"
                  />
                </g>
              </g>
              <g class="layer">
                <use href="#plate" y="112" />
                <g
                  transform="matrix(.94 .45 -.94 .45 285 36)"
                  fill="var(--signal)"
                >
                  <path
                    d="M-5 -5h164v98H-5Z"
                    fill="none"
                    stroke="var(--signal)"
                    stroke-width="3"
                  />
                  <use href="#strip" />
                  <use href="#strip" y="33" />
                  <use href="#strip" y="66" />
                  <path d="M0 109H154V153H0Z" fill="currentColor" />
                  <path
                    d="M10 120H90M10 130H140M10 140H119"
                    stroke="var(--paper)"
                    stroke-width="3"
                  />
                </g>
              </g>
              <g stroke="currentColor" fill="none" pointer-events="none">
                <path
                  d="M361 94l46-53h153M183 233l-48-64H12M390 357l62 63h114"
                />
              </g>
              <g fill="var(--signal)">
                <circle cx="361" cy="94" r="5" />
                <circle cx="183" cy="233" r="5" />
                <circle cx="390" cy="357" r="5" />
              </g>
            </svg>
            <span>Tenant memory</span><span>Token budget</span
            ><span>Model request</span>
          </div>
          <figcaption>
            <span>From tenant memory to model context.</span>
            <a href="#tour">Explore the Console ↓</a>
          </figcaption>
        </figure>
      </div>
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
      <ConsoleTour />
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
.hero h1 {
  letter-spacing: -0.052em;
  font-size: clamp(54px, 6vw, 88px);
}
@media (max-width: 640px) {
  .hero h1 {
    font-size: clamp(38px, 11.8vw, 68px);
  }
}
.cutaway {
  position: relative;
  container-type: inline-size;
}
.cutaway span {
  position: absolute;
  color: var(--ink);
  background: var(--paper);
  border: 0;
  padding: 0.5em 0;
  font:
    600 clamp(12px, 3.1cqw, 19px)/1 "Geist Mono Variable",
    monospace;
}
.cutaway span::before {
  content: "";
  display: inline-block;
  width: 0.45em;
  height: 0.45em;
  background: var(--signal);
  margin: 0 0.45em 0.1em 0;
}
.cutaway span:first-of-type {
  right: 2%;
  top: 86.7%;
}
.cutaway span:nth-of-type(2) {
  left: 2%;
  bottom: 65.3%;
}
.cutaway span:last-of-type {
  right: 3%;
  bottom: 91.5%;
}
figure figcaption {
  align-items: flex-start;
  font-size: 15px;
  font-family: "Geist Variable", sans-serif;
}
figcaption a {
  white-space: nowrap;
}
@media (max-width: 640px) {
  figure figcaption {
    flex-direction: column;

    justify-content: flex-start;
  }
}

@media (prefers-reduced-motion: no-preference) {
  .cutaway svg > g.layer {
    animation: assemble 0.78s cubic-bezier(0.2, 0.7, 0.2, 1) backwards;
  }
  .cutaway svg > g.layer:nth-of-type(2) {
    animation-delay: 0.14s;
  }
  .cutaway svg > g.layer:nth-of-type(3) {
    animation-delay: 0.28s;
  }
  .cutaway svg > g[stroke] path {
    stroke-dasharray: 340;
    animation: annotate 0.65s 0.7s backwards;
  }
  @keyframes assemble {
    from {
      transform: translateY(52px);
      opacity: 0;
    }
  }
  @keyframes annotate {
    from {
      stroke-dashoffset: 340;
    }
  }
}
</style>
