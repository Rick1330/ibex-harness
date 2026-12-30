<script setup lang="ts">
import { tourStep } from "../utils/siteInteractions";
import { requiredSample } from "../data/samples";
import { computed, ref, useState, onBeforeUnmount, onMounted } from "#imports";
const views = [
  {
    name: "Sessions",
    screen: "session-conversation",
    record: "/7c3f9e21/turn-2",
    detail:
      "See which address the agent recalled before it rerouted order #48213.",
  },
  {
    name: "Timeline",
    screen: "session-timeline",
    record: "/7c3f9e21",
    detail: "Compare all four turns, from the first lookup to the final reply.",
  },
  {
    name: "Memory lineage",
    screen: "memory-lineage",
    record: "/8e2c4a1f",
    detail:
      "Trace a refund preference back to the conversation where the customer shared it.",
  },
  {
    name: "Agents",
    screen: "agent-detail",
    record: "/support-concierge",
    detail: "Inspect Support Concierge’s activity, model and active directive.",
  },
  {
    name: "Traces",
    screen: "run-detail",
    record: "/c41d09aa",
    detail:
      "Find the model call that timed out and see which evidence survived.",
  },
  {
    name: "Evidence",
    screen: "evidence",
    record: "",
    detail:
      "Check which runs have complete captures and which deliveries still need attention.",
  },
];
const shots = import.meta.glob<string>(
  "../assets/tour/{session-conversation,session-timeline,memory-lineage,agent-detail,run-detail,evidence}-{1440,768,390}-{light,dark}.png",
  { eager: true, query: "?url", import: "default" },
);
const theme = useState<string>("theme");
const selected = ref(0);
const current = computed(() => requiredSample(views.at(selected.value)));
function source(width: number) {
  return shots[
    `../assets/tour/${current.value.screen}-${width}-${theme.value}.png`
  ];
}
const track = ref<HTMLElement>();
const panel = ref<HTMLElement>();
const manual = ref(false);
let previous = -1;
let frame = 0;
function updatePosition() {
  frame = 0;
  if (!track.value || !panel.value) return;
  if (manual.value) return;
  const distance = track.value.offsetHeight - panel.value.offsetHeight;
  if (distance <= 1) return;
  const offset = Number.parseFloat(getComputedStyle(panel.value).top);
  if (!Number.isFinite(offset)) return;
  const progress = (offset - track.value.getBoundingClientRect().top) / distance;
  const step = tourStep(progress, views.length);
  if (step === previous) return;
  previous = step;
  if (panel.value.querySelector(":focus-visible")) return;
  selected.value = step;
}
function schedule() {
  if (!frame) frame = requestAnimationFrame(updatePosition);
}
onMounted(() => {
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  schedule();
});
onBeforeUnmount(() => {
  window.removeEventListener("scroll", schedule);
  window.removeEventListener("resize", schedule);
  cancelAnimationFrame(frame);
});
function toggleScroll() {
  manual.value = !manual.value;
  track.value?.scrollIntoView({ block: "start" });
  if (manual.value) return;
  previous = -1;
  schedule();
}
function move(index: number) {
  selected.value = (index + views.length) % views.length;
  document.getElementById("tour-" + selected.value)?.focus({ preventScroll: true });
}
</script>
<template>
  <section id="tour" aria-labelledby="tour-title">
    <h2 id="tour-title">Follow a request through the Console.</h2>
    <div ref="track" class="track" :class="{ manual }">
    <div ref="panel" class="tour-panel">
    <div class="tour-tools">
      <small>Sample workspace · {{ selected + 1 }} / {{ views.length }}</small>
      <button type="button" class="scroll-toggle" @click="toggleScroll">{{ manual ? 'Enable scroll tour' : 'Skip scroll tour ↓' }}</button>
    </div>
    <div class="browser">
      <div
        class="tabs"
        role="tablist"
        aria-label="Console features"
        @keydown.right.prevent="move(selected + 1)"
        @keydown.left.prevent="move(selected - 1)"
        @keydown.home.prevent="move(0)"
        @keydown.end.prevent="move(views.length - 1)"
      >
        <button
          v-for="(view, i) in views"
          :id="'tour-' + i"
          :key="view.screen"
          role="tab"
          aria-controls="tour-view"
          :aria-selected="selected === i"
          :tabindex="selected === i ? 0 : -1"
          @click="move(i)"
        >
          {{ view.name }}
        </button>
      </div>
      <div id="tour-view" role="tabpanel" :aria-labelledby="'tour-' + selected">
        <div class="caption">
          <span>{{ current.detail }}</span
          ><a :href="'/demo/#' + current.screen + current.record"
            >Open in Console →</a
          >
        </div>
        <a
          class="frame"
          :href="'/demo/#' + current.screen + current.record"
          :aria-label="'Explore ' + current.name + ' in the sample Console'"
        >
          <picture :key="current.screen">
            <source media="(max-width: 600px)" :srcset="source(390)" >
            <source media="(max-width: 1100px)" :srcset="source(768)" >
            <img
              loading="lazy"
              :src="source(1440)"
              :alt="current.name + ' · IBEX Console sample'"
            > </picture
        ></a>
      </div>
    </div>
    </div>
    </div>
  </section>
</template>
<style scoped>
.tour-tools { padding:10px 0; display:flex; align-items:center; justify-content:space-between; gap:12px }
.tour-tools button { border:1px solid var(--line); border-radius:6px; padding:7px 12px; font-size:14px; cursor:pointer }
.tour-tools button:hover { background:var(--panel) }
#tour {
  padding: clamp(38px, 4vw, 60px) 0;
  border-bottom: 1px solid var(--line);
  scroll-margin-top: 80px;
}
h2 {
  font-size: clamp(32px, 3.4vw, 52px);
  line-height: 1.06;
  letter-spacing: -0.055em;
  margin: 10px 0 28px;
  font-weight: 570;
}
.browser {
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
}
.tabs,
.caption {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0 clamp(18px, 2.6vw, 42px);
  padding: 0 2.2%;
  border-bottom: 1px solid var(--line);
}
.tabs button {
  font-size: 17px;
  letter-spacing: -0.02em;
  font-weight: 520;
  color: var(--muted);
  min-height: 62px;
}
.tabs button[aria-selected="true"] {
  color: var(--ink);
  box-shadow: inset 0 -3px var(--signal);
}
.caption {
  justify-content: space-between;
  padding-block: 17px;
  color: var(--muted);
  gap: 10px;
}
.caption a {
  color: var(--signal);
  font-weight: 580;
}
.frame {
  display: block;
  padding: 2%;
  background:
    repeating-linear-gradient(
      135deg,
      transparent 0 5px,
      color-mix(in srgb, var(--line) 45%, transparent) 5px 6px
    ),
    var(--paper);
  border-radius: 0 0 10px 10px;
}
picture {
  display: block;
  overflow: hidden;
  aspect-ratio: 1240/720;
  box-shadow: 0 8px 18px #0001;
  border: 1px solid var(--line);
  border-radius: 7px;
}
img {
  display: block;
  width: 116.13%;
  max-width: none;
  margin: -4.52% 0 0 -16.13%;
}
.tour-panel { background:var(--paper) }
.track { scroll-margin-top:76px }
.scroll-toggle { display:none }
@media (prefers-reduced-motion:no-preference) and (min-height:680px) {
  .track:not(.manual) { height:calc(270svh - 75px) }
  .track:not(.manual) .tour-panel { position:sticky; top:76px }
  .tour-tools .scroll-toggle { display:block; min-height:34px; font-size:13px }
  .track:not(.manual) picture { max-height:calc(100svh - 325px); width:100% }
  .track:not(.manual) .caption { min-height:78px }
}
@media (prefers-reduced-motion: no-preference) {
  picture {
    animation: reveal 0.32s ease-out;
  }
  @keyframes reveal {
    from {
      opacity: 0.6;
      transform: translateY(5px);
    }
  }
}
@media (max-width: 1000px) {
  .tabs button {
    font-size: 15px;
    min-height: 48px;
  }
  .caption {
    font-size: 15px;
  }
}
@media (max-width: 1100px) {
  picture {
    aspect-ratio: 768/620;
    max-width: 768px;
    margin: auto;
  }
  img {
    margin: 0;
    width: 100%;
  }
}
@media (max-width: 720px) {
  .tabs,
  .caption {
    padding-inline: 14px;
  }
  .tour-tools small { font-size:11px; letter-spacing:0 }
  .tour-tools .scroll-toggle { padding:5px; font-size:12px }
  .track:not(.manual) picture { max-height:calc(100svh - 425px) }
  .tabs {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 0 8px;
  }
  .tabs button {
    text-align: left;
    font-size: 14px;
  }
}
@media (max-width: 600px) {
  picture {
    max-width: 390px;
    margin: auto;
    aspect-ratio: 390/665;
  }
  img {
    margin: -14.35% 0 0;
    width: 100%;
  }
}
</style>
