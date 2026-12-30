<script setup lang="ts">
import { docs } from "../data/navigation";
const stages = [
  {
    title: "Verify the caller",
    body: "The proxy checks the credential and agent before looking up memories. Missing tenant scope stops the request.",
    href: docs + "/proxy/authentication",
    action: "Authentication",
  },
  {
    title: "Build the context",
    body: "The context service looks up the directive, cached memories and semantic matches in parallel. It ranks what comes back.",
    href: docs + "/context/ranking-and-packing",
    action: "Ranking and packing",
  },
  {
    title: "Trace the response",
    body: "Follow a model call back to the session. For governed requests, check whether the evidence write succeeded.",
    href: "/demo/#run-detail/c41d09aa",
    action: "Inspect a sample trace",
  },
];
</script>
<template>
  <section class="path" aria-labelledby="path-title">
    <small>Request lifecycle</small>
    <h2 id="path-title">How a request works.</h2>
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
              d="M155 68l10 11 20-23"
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
              v-for="y in [46, 23, 0]"
              :key="y"
              :transform="'translate(0 ' + y + ')'"
            >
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
  padding: var(--section-space, 56px) 0 0;
}
h2 {
  font-size: var(--section-heading, 40px);
  line-height: 1.07;
  letter-spacing: -0.045em;
  margin: 18px 0 34px;
  font-weight: 560;
}
.stages {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 14px;
}
.stages a {
  display: flex;
  flex-direction: column;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 9px;
  overflow: hidden;
}
.stages a:hover {
  border-color: var(--signal);
  color: var(--ink);
}
svg {
  display: block;
  width: 100%;
  height: auto;
  background: radial-gradient(var(--line) 0.7px, transparent 0.9px) center/13px
    13px;
  border-bottom: 1px solid var(--line);
}
h3 {
  font-size: clamp(22px, 1.8vw, 27px);
  letter-spacing: -0.04em;
  font-weight: 570;
  margin: 22px 24px 8px;
}
p {
  font-size: 16px;
  margin: 0 24px 22px;
}
span {
  font-size: 14px;
  margin: auto 24px 23px;
  font-weight: 560;
  color: var(--signal);
}
@media (max-width: 800px) {
  .stages {
    grid-template-columns: 1fr;
  }
  svg {
    max-height: 145px;
  }
}
</style>
