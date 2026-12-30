<script setup lang="ts">
import { ref } from "vue";
import { docs } from "../data/navigation";
const paused = ref(false);
const stages = [
  {
    title: "Verify the caller",
    body: "The proxy checks the agent’s credentials and tenant before it looks up memories.",
    href: docs + "/proxy/authentication",
    action: "Authentication",
  },
  {
    title: "Build the context",
    body: "IBEX ranks relevant memories and fits them into the model’s token budget.",
    href: docs + "/context/ranking-and-packing",
    action: "Ranking and packing",
  },
  {
    title: "Trace the response",
    body: "See which memories reached the model and how long each step took.",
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
              d="M12 42h54q12 0 12 12v4q0 12 12 12h60m-138 28h54q12 0 12-12v-4q0-12 12-12M190 70h150"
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
              d="M0 70h132m76 0h132"
              stroke-dasharray="4 4"
            />
            <path d="M302 64l8 6-8 6" />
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
              d="M0 70h77m0-41v82m0-41h38m-38-41h108m-108 82h136"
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
  position: relative;
  scroll-margin-top: 86px;
  max-width: 1080px;
  margin: clamp(44px, 6.5vh, 80px) auto clamp(48px, 7vh, 88px);
}
.caption h2 {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.motion {
  position: absolute;
  z-index: 1;
  top: 0;
  right: 0;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  border: 1px solid var(--line);
  color: var(--muted);
  cursor: pointer;
}
.motion:hover { color: var(--ink); border-color: currentColor }
.stages { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)) }
.stages a { display: flex; flex-direction: column; align-items: center; color: var(--ink) }
.stages a:focus-visible { outline: 2px solid currentColor; outline-offset: 3px }
.stages a:is(:hover,:focus-visible) span { text-decoration: underline; text-underline-offset: 4px }
.stages svg { display: block; width: 100%; height: auto }
.stages h3 { font-size: 19px; letter-spacing: -.03em; font-weight: 570; margin: 10px 0 6px }
.stages p { font-size: 15px; line-height: 1.5; max-width: min(35ch, 90%); margin: 0 auto 13px; color: var(--muted) }
.stages span { font-size: 14px; margin-top: auto; font-weight: 560 }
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
  0%, 30% { transform: translateY(-12px); opacity: .65 }
  40%, 84% { transform: translateY(0); opacity: 1 }
  94%, 100% { transform: translateY(-12px); opacity: .65 }
}
@keyframes draw {
  0%, 59% { stroke-dashoffset: 100 }
  71%, 86% { stroke-dashoffset: 0 }
  95%, 100% { stroke-dashoffset: -100 }
}
@media (prefers-reduced-motion: reduce) { .motion { display: none } }
@media (max-width: 800px) {
  .path { max-width: 500px; margin-block: 42px }
  .caption { display: flex; align-items: center; justify-content: space-between; margin-bottom: 18px }
  .caption h2 { position: static; clip-path: none; width: auto; height: auto; font-size: 18px; font-weight: 560 }
  .motion { position: static }
  .stages { grid-template-columns: 1fr; gap: 28px; text-align: left }
  .stages a { display: grid; grid-template-columns: 29% 1fr; column-gap: 14px }
  .stages svg { grid-row: 1 / 4; align-self: start; margin-top: 3px; stroke-width: 2.5 }
  .stages h3 { font-size: 17px; margin: 0 0 5px }
  .stages p { max-width: none; margin: 0 0 8px; font-size: 14px }
}
</style>
