<script setup lang="ts">
import { tourStep } from "../utils/siteInteractions";
import { requiredSample } from "../data/samples";
import { computed, ref, useState, onBeforeUnmount, onMounted } from "#imports";
const views = [
  {
    name: "Sessions",
    screen: "session-conversation",
    record: "/7c3f9e21/turn-2",
    title: "What did the customer mean?",
    detail: "“Can you send it to my office instead?” Open the second turn to see how Support Concierge found the address and called the carrier.",
    action: "Read the conversation",
  },
  {
    name: "Timeline",
    screen: "session-timeline",
    record: "/7c3f9e21",
    title: "Where did the time go?",
    detail: "Compare the four turns of order #48213. Select a turn to separate memory retrieval, the model call and the carrier response.",
    action: "Inspect the timeline",
  },
  {
    name: "Memory lineage",
    screen: "memory-lineage",
    record: "/8e2c4a1f",
    title: "Who supplied that preference?",
    detail: "A customer asked for a refund to their original card. Follow that sentence to the saved preference and see where it appeared again.",
    action: "Trace the memory",
  },
  {
    name: "Agents",
    screen: "agent-detail",
    record: "/support-concierge",
    title: "Which instructions were active?",
    detail: "Open Support Concierge to compare its sessions and memories with the directive that guided its replies.",
    action: "Inspect the agent",
  },
  {
    name: "Traces",
    screen: "run-detail",
    record: "/c41d09aa",
    title: "What failed at checkout?",
    detail: "The discount request reached the provider and timed out. Find the failed call and check which parts of the trace survived.",
    action: "Find the timeout",
  },
  {
    name: "Evidence",
    screen: "evidence",
    record: "",
    title: "Was the run captured?",
    detail: "A successful reply can still leave a gap in the evidence. Compare complete and partial records, then inspect delivery attempts.",
    action: "Check the evidence",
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
  if (panel.value.querySelector(":focus-visible")) return;
  previous = step;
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
    <div ref="panel" class="tour-panel" @focusout="schedule">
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
      <div id="tour-view" :class="{ reverse: selected % 2 === 1 }" role="tabpanel" :aria-labelledby="'tour-' + selected">
        <div :key="current.name" class="caption">
          <small>0{{ selected + 1 }} / {{ current.name }}</small>
          <h3>{{ current.title }}</h3>
          <p>{{ current.detail }}</p>
          <a :href="'/demo/#' + current.screen + current.record">{{ current.action }} →</a>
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
#tour { padding:clamp(40px,5vw,84px) 0; border-bottom:1px solid var(--line); scroll-margin-top:76px }
h2 { font-size:clamp(32px,3.5vw,54px); line-height:1.06; letter-spacing:-.052em; margin:0 0 30px; font-weight:560 }
.track { scroll-margin-top:76px }
.tour-panel { background:var(--paper) }
.tour-tools { display:flex; justify-content:space-between; align-items:center; min-height:54px }
.tour-tools small,.caption small { font-size:12px }
.tour-tools .scroll-toggle { display:none; color:var(--muted); font-size:13px }
.tabs { display:flex; gap:clamp(12px,2.6vw,38px); border-block:1px solid var(--line) }
.tabs button { color:var(--muted); min-height:54px; font-size:16px; letter-spacing:-.02em; font-weight:510 }
.tabs button[aria-selected=true] { box-shadow:inset 0 -2px var(--ink); color:var(--ink) }
#tour-view { display:grid; grid-template-columns: minmax(0,29fr) minmax(0,66fr); gap:5%; align-items:center; padding:clamp(30px,4vw,60px) 0 }
.caption h3 { font-size:clamp(30px,3.15vw,48px); font-weight:540; line-height:1.06; letter-spacing:-.05em; margin:16px 0 }
.caption p { font-size:clamp(16px,1.25vw,19px); line-height:1.5; color:var(--muted); margin-bottom:22px }
.caption a { text-decoration:underline; text-underline-offset:5px; font-weight:520 }
.frame { display:block; padding:1.4%; border-radius:12px; border:1px solid var(--line); background:var(--panel); box-shadow:0 15px 32px #0000000c }
picture { display:block; aspect-ratio:1240/790; overflow:hidden; border-radius:6px; border:1px solid var(--line) }
img { display:block; width:116.13%; max-width:none; margin:-4.52% 0 0 -16.13% }
@media (min-width:901px) {
  #tour-view.reverse { grid-template-columns:minmax(0,66fr) minmax(0,29fr) }
  .reverse .frame { grid-column:1; grid-row:1 }
  .reverse .caption { grid-column:2; grid-row:1 }
}
@media (max-width:1100px) {
  picture { aspect-ratio:768/640 }
  img { margin:0; width:100% }
}
@media (max-width:900px) {
  #tour-view { grid-template-columns:minmax(0,1fr); gap:22px; padding:24px 0 }
  .caption small { display:none }
  .caption h3 { margin:0 0 10px; font-size:28px }
  .caption p { font-size:15px; margin:0 0 10px }
  .tabs { gap:0 20px; flex-wrap:wrap }
  .tabs button { font-size:14px; min-height:44px }
}
@media (max-width:650px) {
  .tabs { display:grid; grid-template-columns:repeat(3,1fr); gap:0 6px }
  .tabs button { font-size:13px }
  .tour-tools small { font-size:10px; letter-spacing:0 }
  .tour-tools .scroll-toggle { font-size:12px }
}
@media (max-width:600px) {
  picture { aspect-ratio:390/620; max-width:390px; margin:auto }
  img { margin-top:-14.35% }
}
@media (prefers-reduced-motion:no-preference) and (min-height:680px) {
  .track:not(.manual) { height:calc(270svh - 75px) }
  .track:not(.manual) .tour-panel { position:sticky; top:76px }
  .tour-tools .scroll-toggle { display:block }
  .track:not(.manual) picture { max-height:calc(100svh - 350px); width:100% }
  .caption,picture { animation:reveal .28s ease-out }
  @keyframes reveal { from { opacity:.35; transform:translateY(5px) } }
}
@media (prefers-reduced-motion:no-preference) and (min-height:680px) and (max-width:900px) {
  .track:not(.manual) picture { max-height:calc(100svh - 485px) }
}
</style>
