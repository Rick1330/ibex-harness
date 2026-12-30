<script setup lang="ts">
import { ref } from "vue";
import { docs } from "../data/navigation";
const paused = ref(false);
const stages = [
  {
    title: "Verify the caller",
    body: "The proxy checks the credential and agent. Without a tenant scope, the request stops here.",
    href: docs + "/proxy/authentication",
    action: "Authentication",
  },
  {
    title: "Build the context",
    body: "IBEX ranks memories for this request and packs the best matches alongside the agent’s directive.",
    href: docs + "/context/ranking-and-packing",
    action: "Ranking and packing",
  },
  {
    title: "Trace the response",
    body: "Open a trace to see which memories reached the model and how long each step took.",
    href: "/demo/#run-detail/c41d09aa",
    action: "Inspect a sample trace",
  },
];
</script>
<template>
  <section id="how-it-works" class="path" :class="{ paused }" aria-labelledby="path-title">
    <div class="caption">
      <h2 id="path-title">How a request works</h2>
      <button type="button" class="motion" :aria-label="(paused ? 'Play' : 'Pause') + ' request animation'" @click="paused = !paused">
        <svg viewBox="0 0 12 12" width="12" height="12" fill="currentColor" aria-hidden="true">
          <path :d="paused ? 'M2 1v10l9-5Z' : 'M2 1h3v10H2ZM7 1h3v10H7Z'" />
        </svg>
        {{ paused ? 'Play' : 'Pause' }}
      </button>
    </div>
    <div class="stages">
      <NuxtLink v-for="(stage, i) in stages" :key="stage.title" :to="stage.href" :external="stage.href.startsWith('/demo/')">
        <svg
          viewBox="0 0 340 140"
          aria-hidden="true"
          fill="none"
          stroke="currentColor"
          stroke-linejoin="round"
          stroke-linecap="round"
        >
          <g v-if="i === 0">
            <path
              d="M12 42h54q12 0 12 12v4q0 12 12 12h60m-138 28h54q12 0 12-12v-4q0-12 12-12M190 70h130"
              stroke-dasharray="4 5"
            />
            <path class="effect pulse" pathLength="100" d="M65 42q13 0 13 12v4q0 12 12 12h230" />
            <rect
              v-for="y in [30, 86]"
              :key="y"
              x="20"
              :y="y"
              width="45"
              height="24"
              rx="4"
              fill="var(--panel)"
            />
            <path d="M30 39h18m-18 6h25m-25 50h18m-18 6h25" />
            <path
              d="M170 26l36 14v27q0 26-36 47-36-21-36-47V40Z"
              fill="var(--panel)"
              stroke-width="1.5"
            />
            <path
              class="effect check" pathLength="100" d="M155 68l10 11 20-23"
              stroke="var(--signal)"
              stroke-width="3"
            />
            <path d="M302 64l8 6-8 6" />
          </g>
          <g v-else-if="i === 1">
            <path
              d="M12 70h120m76 0h113M302 64l8 6-8 6"
              stroke-dasharray="4 4"
            />
            <g
              v-for="(y, layer) in [46, 23, 0]"
              :key="y"
              :transform="'translate(0 ' + y + ')'"
            >
              <g class="effect layer" :style="{ animationDelay: layer * 0.36 + 's' }">
              <path
                d="M109 48l61-29 61 29v5l-61 29-61-29Z"
                fill="var(--panel)"
              />
              <path d="M109 48l61 29 61-29M170 77v5" />
              <path
                d="M140 48l30-14 30 14-30 14Z"
                fill="var(--signal)"
                stroke="var(--signal)"
              />
              </g>
            </g>
          </g>
          <g v-else>
            <path
              d="M12 70h65m0-41v82m0-41h38m-38-41h108m-108 82h136"
              stroke-dasharray="4 4"
            />
            <g
              v-for="(w, j) in [100, 74, 62]"
              :key="w"
              :transform="
                'translate(' + (114 + j * 44) + ' ' + (29 + j * 41) + ')'
              "
            >
              <rect y="-10" :width="w" height="20" rx="3" fill="var(--panel)" />
              <path
                class="effect span" pathLength="100"
                :style="{ animationDelay: j * 0.36 + 's' }"
                :d="'M8 0h' + (w - 16)"
                :stroke="j === 1 ? 'var(--signal)' : 'currentColor'"
                stroke-width="3"
              />
            </g>
            <circle cx="77" cy="70" r="4" fill="var(--signal)" stroke="none" />
          </g>
        </svg>
        <h3>{{ stage.title }}</h3>
        <p>{{ stage.body }}</p>
        <span>{{ stage.action }} ↗</span>
      </NuxtLink>
    </div>
  </section>
</template>
<style scoped>
.path {
  scroll-margin-top: 86px;
  max-width: 1120px;
  margin: 36px auto 42px;
  text-align: left;
}
.caption, .motion { display: flex; align-items: center; }
.caption { justify-content: space-between; margin-bottom: 10px }
.caption h2 { font-size: 17px; font-weight: 560; letter-spacing: -.025em; margin: 0 }
.motion { gap: 7px; font-size: 14px; color: var(--muted); padding: 6px; cursor: pointer }
.motion:hover { color: var(--ink) }
.stages {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  border: 1px solid var(--line);
  border-radius: 10px;
  overflow: hidden;
  background: var(--panel);
}
.stages a { display: flex; flex-direction: column; color: var(--ink); padding-bottom: 20px }
.stages a + a { border-left: 1px solid var(--line) }
.stages a:focus-visible { outline: 2px solid currentColor; outline-offset: -3px }
.stages a:is(:hover,:focus-visible) span { text-decoration: underline; text-underline-offset: 4px }
.stages svg {
  display: block;
  width: 100%;
  max-height: 132px;
  background: radial-gradient(var(--line) .8px, transparent 1px) center/13px 13px;
  border-bottom: 1px solid var(--line);
}
.stages h3 { font-size: 20px; letter-spacing: -.03em; font-weight: 570; margin: 17px 22px 6px }
.stages p { font-size: 15px; line-height: 1.5; margin: 0 22px 17px; color: var(--muted) }
.stages span { font-size: 14px; margin: auto 22px 0; font-weight: 560 }
.pulse { opacity: 0; stroke-width: 4; stroke-dasharray: 5 100 }
@media (prefers-reduced-motion: no-preference) {
  .pulse { animation: travel 8s linear infinite }
  .check { stroke-dasharray: 100; animation: verify 8s ease infinite }
  .layer { animation: stack 8s ease infinite }
  .span { stroke-dasharray: 100; animation: draw 8s ease infinite }
  .paused .effect { animation-play-state: paused }
}
@keyframes travel {
  0% { stroke-dashoffset: 5; opacity: 0 }
  3%, 28% { opacity: 1 }
  30%, 100% { stroke-dashoffset: -100; opacity: 0 }
}
@keyframes verify {
  0%, 9% { stroke-dashoffset: 100 }
  16%, 96% { stroke-dashoffset: 0 }
  100% { stroke-dashoffset: -100 }
}
@keyframes stack {
  0%, 30% { transform: translateY(-12px); opacity: .35 }
  40%, 84% { transform: translateY(0); opacity: 1 }
  94%, 100% { transform: translateY(-12px); opacity: .35 }
}
@keyframes draw {
  0%, 59% { stroke-dashoffset: 100 }
  71%, 86% { stroke-dashoffset: 0 }
  95%, 100% { stroke-dashoffset: -100 }
}
@media (prefers-reduced-motion: reduce) { .motion { display: none } }
@media (max-width: 800px) {
  .stages { grid-template-columns: 1fr }
  .stages a + a { border-left: 0; border-top: 1px solid var(--line) }
  .stages svg { max-height: 104px }
}
</style>
