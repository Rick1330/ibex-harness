<script setup lang="ts">
import { tourStep } from "../utils/siteInteractions";
import { requiredSample } from "../data/samples";
import { computed, ref, useState, onBeforeUnmount, onMounted } from "#imports";
const views = [
  {
    name: "Sessions",
    screen: "session-conversation",
    record: "/7c3f9e21/turn-2",
    title: "How did the agent know the address?",
    detail:
      "In turn two, Support Concierge recalls the office address and sends it to the carrier.",
    action: "Read the conversation",
  },
  {
    name: "Timeline",
    screen: "session-timeline",
    record: "/7c3f9e21",
    title: "Where did the time go?",
    detail:
      "Compare recall, context packing and model time across four turns of order #48213.",
    action: "Inspect the timeline",
  },
  {
    name: "Memory lineage",
    screen: "memory-lineage",
    record: "/8e2c4a1f",
    title: "Where did the refund preference come from?",
    detail:
      "Follow the customer’s exact words to the saved memory and the next request that used it.",
    action: "Trace the memory",
  },
  {
    name: "Agents",
    screen: "agent-detail",
    record: "/support-concierge",
    title: "Which instructions were active?",
    detail:
      "Compare the agent’s sessions and memories with the directive that guided its replies.",
    action: "Inspect the agent",
  },
  {
    name: "Traces",
    screen: "run-detail",
    record: "/c41d09aa",
    title: "What failed at checkout?",
    detail:
      "The model timed out. Inspect the failed call and the spans that completed before it.",
    action: "Find the timeout",
  },
  {
    name: "Evidence",
    screen: "evidence",
    record: "",
    title: "Was the run captured?",
    detail:
      "Compare complete and partial records, then check which deliveries need attention.",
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
const enlarged = ref(false);
const zoom = ref<HTMLDialogElement>();
const track = ref<HTMLElement>();
const panel = ref<HTMLElement>();
const manual = ref(false);
const paused = computed(() => manual.value || enlarged.value);
let previous = -1;
let frame = 0;
function updatePosition() {
  frame = 0;
  if (!track.value || !panel.value) return;
  if (paused.value) return;
  const distance = track.value.offsetHeight - panel.value.offsetHeight;
  if (distance <= 1) return;
  const offset = Number.parseFloat(getComputedStyle(panel.value).top);
  if (!Number.isFinite(offset)) return;
  const progress =
    (offset - track.value.getBoundingClientRect().top) / distance;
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
  if (paused.value) return;
  previous = -1;
  schedule();
}
function move(index: number) {
  selected.value = (index + views.length) % views.length;
  document
    .getElementById("tour-" + selected.value)
    ?.focus({ preventScroll: true });
}
</script>
<template>
  <section id="tour" aria-labelledby="tour-title">
    <h2 id="tour-title">Follow a request through the Console.</h2>
    <div ref="track" class="track" :class="{ manual }">
      <div ref="panel" class="tour-panel" @focusout="schedule">
        <div class="tour-tools">
          <small
            >Sample workspace · {{ selected + 1 }} / {{ views.length }}</small
          >
          <button type="button" class="scroll-toggle" @click="toggleScroll">
            {{ manual ? "Enable scroll tour" : "Skip scroll tour ↓" }}
          </button>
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
          <div
            id="tour-view"
            role="tabpanel"
            :aria-labelledby="'tour-' + selected"
          >
            <div :key="current.name" class="caption">
              <div>
                <h3>{{ current.title }}</h3>
                <p>{{ current.detail }}</p>
              </div>
              <a :href="'/demo/#' + current.screen + current.record"
                >{{ current.action }} →</a
              >
            </div>
            <button
              type="button"
              class="frame"
              :aria-label="'Enlarge ' + current.name + ' preview'"
              aria-haspopup="dialog"
              @click="
                enlarged = true;
                zoom?.showModal();
              "
            >
              <picture :key="current.screen">
                <source media="(max-width: 600px)" :srcset="source(390)" >
                <source media="(max-width: 1100px)" :srcset="source(768)" >
                <img
                  loading="lazy"
                  :src="source(1440)"
                  :alt="current.name + ' · IBEX Console sample'"
                >
              </picture>
            </button>
            <dialog
              ref="zoom"
              :aria-label="current.name + ' preview'"
              @click.self="zoom?.close()"
              @close="
                enlarged = false;
                schedule();
              "
            >
              <div class="zoom-tools">
                <b>{{ current.name }}</b
                ><button type="button" autofocus @click="zoom?.close()">
                  Close ×
                </button>
              </div>
              <div v-if="enlarged" class="enlarged">
                <img
                  :src="source(1440)"
                  :alt="current.name + ' · Full sample Console'"
                >
              </div>
            </dialog>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
#tour {
  width: min(92vw, 1620px);
  margin-inline: calc((100% - min(92vw, 1620px)) / 2);
  padding: clamp(32px, 4vw, 68px) 0;
  border-bottom: 1px solid var(--line);
  scroll-margin-top: 76px;
}
h2 {
  font-size: clamp(32px, 3.5vw, 54px);
  line-height: 1.06;
  letter-spacing: -0.052em;
  margin: 0 0 20px;
  font-weight: 560;
}
.track {
  scroll-margin-top: 76px;
}
.tour-panel {
  position: relative;
  background: var(--paper);
}
.tour-tools {
  display: flex;
  align-items: center;
  gap: 20px;
  position: absolute;
  right: 0;
  top: 0;
  height: 56px;
}
.tour-tools small {
  font-size: 12px;
}
.scroll-toggle {
  display: none;
  color: var(--muted);
  font-size: 14px;
}
.tabs {
  display: flex;
  gap: clamp(16px, 2.6vw, 42px);
  border-block: 1px solid var(--line);
}
.tabs button {
  color: var(--muted);
  min-height: 54px;
  font-size: clamp(16px, 1.1vw, 19px);
  letter-spacing: -0.02em;
  font-weight: 510;
}
.tabs button[aria-selected="true"] {
  box-shadow: inset 0 -2px var(--ink);
  color: var(--ink);
}
.caption,
.zoom-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: clamp(18px, 1.7vw, 26px) 0;
}
.caption h3 {
  font-size: clamp(24px, 2vw, 36px);
  font-weight: 560;
  line-height: 1.15;
  letter-spacing: -0.04em;
  margin: 0 0 6px;
}
.caption p {
  font-size: clamp(16px, 1.2vw, 20px);
  line-height: 1.45;
  color: var(--muted);
  margin: 0;
  max-width: none;
}
.caption a {
  text-decoration: underline;
  text-underline-offset: 5px;
  font-weight: 520;
  white-space: nowrap;
  font-size: clamp(16px, 1.1vw, 19px);
}
.frame {
  display: block;
  width: 100%;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: var(--panel);
  box-shadow: 0 12px 32px #00000012;
  cursor: zoom-in;
  overflow: hidden;
  position: relative;
}
.frame::after {
  content: "⤢  Enlarge";
  position: absolute;
  right: 14px;
  bottom: 14px;
  padding: 7px 12px;
  background: var(--ink);
  color: var(--paper);
  border-radius: 6px;
  font-size: 14px;
  font-weight: 550;
}
picture {
  display: block;
  aspect-ratio: 1240/904;
  overflow: hidden;
}
img {
  display: block;
  width: 116.13%;
  max-width: none;
  margin: -4.52% 0 0 -16.13%;
}
dialog {
  margin: auto;
  width: 96vw;
  max-width: none;
  padding: 0;
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--ink);
  border-radius: 12px;
  max-height: 94svh;
}
dialog::backdrop {
  background: #000a;
}
.zoom-tools {
  height: 54px;
  padding: 0 18px;
  border-bottom: 1px solid var(--line);
}
.enlarged {
  max-height: calc(94svh - 58px);
  overflow: auto;
  overscroll-behavior: contain;
}
.enlarged img {
  width: 100%;
  min-width: 1580px;
  margin: 0;
}
@media (max-width: 1200px) {
  .tour-tools small {
    display: none;
  }
}
@media (max-width: 1100px) {
  picture {
    aspect-ratio: 768/904;
  }
  img {
    margin: -7.29% 0 0;
    width: 100%;
  }
}
@media (max-width: 900px) {
  .caption {
    display: block;
    padding: 18px 0;
  }
  .caption p {
    margin: 0 0 10px;
  }
  .tabs {
    gap: 0 20px;
    flex-wrap: wrap;
  }
  .tabs button {
    font-size: 15px;
    min-height: 44px;
  }
}
@media (max-width: 650px) {
  .tabs {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 0 6px;
  }
  .tabs button {
    font-size: 14px;
  }
}
@media (max-width: 600px) {
  picture {
    aspect-ratio: 390/788;
  }
  img {
    margin-top: -14.35%;
  }
}
@media (prefers-reduced-motion: no-preference) and (min-height: 840px) and (min-width: 1101px) {
  .track:not(.manual)::after {
    content: "";
    display: block;
    height: clamp(1150px, 150svh, 2100px);
  }
  .track:not(.manual) .tour-panel {
    position: sticky;
    top: 76px;
  }
  .tour-tools .scroll-toggle {
    display: block;
  }
  .track:not(.manual) picture {
    max-height: calc(100svh - 300px);
    width: 100%;
  }
}
</style>
