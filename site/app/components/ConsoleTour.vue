<script setup lang="ts">
import { tourStep } from "../utils/siteInteractions";
import { requiredSample } from "../data/samples";
import {
  computed,
  ref,
  watch,
  useFetch,
  onBeforeUnmount,
  onMounted,
} from "#imports";
const views = [
  {
    name: "Sessions",
    screen: "session-conversation",
    record: "/7c3f9e21",
    title: "How did the agent know the address?",
    detail:
      "The customer said “my office.” A saved address gave the agent what it needed to reroute order #48213. Select a turn to see the exchange.",
    action: "Read the conversation",
  },
  {
    name: "Timeline",
    screen: "session-timeline",
    record: "/7c3f9e21",
    title: "Where did the time go?",
    detail:
      "The second turn took 1.3 seconds. Only 41 milliseconds went to memory retrieval. Compare the time and context used by each turn.",
    action: "Inspect the timeline",
  },
  {
    name: "Memory lineage",
    screen: "memory-lineage",
    record: "/8e2c4a1f",
    title: "Who supplied that preference?",
    detail:
      "A customer asked for a refund to their original card. Follow that sentence to the saved preference and see where it appeared again.",
    action: "Trace the memory",
  },
  {
    name: "Agents",
    screen: "agent-detail",
    record: "/support-concierge",
    title: "Which instructions were active?",
    detail:
      "Open Support Concierge to compare its sessions and memories with the directive that guided its replies.",
    action: "Inspect the agent",
  },
  {
    name: "Traces",
    screen: "run-detail",
    record: "/c41d09aa",
    title: "What failed at checkout?",
    detail:
      "The discount request reached the provider and timed out. Find the failed call and check which parts of the trace survived.",
    action: "Find the timeout",
  },
  {
    name: "Evidence",
    screen: "evidence",
    record: "",
    title: "Was the run captured?",
    detail:
      "The failed checkout left a partial record. Compare it with published runs to see what was captured and where delivery stopped.",
    action: "Check the evidence",
  },
];
const {
  data: sample,
  error,
  refresh,
} = useFetch("/fixtures/snapshot.json", {
  key: "console-tour",
  transform(snapshot) {
    const { agents, sessions, memories } = snapshot.illustrations;
    return {
      session: requiredSample(
        sessions.rows.find((row) => row.id === "7c3f9e21"),
      ).fields,
      agent: requiredSample(
        agents.rows.find((row) => row.id === "support-concierge"),
      ).fields,
      memory: requiredSample(memories.rows.find((row) => row.id === "8e2c4a1f"))
        .fields,
      traces: snapshot.traces.slice(0, 4),
    };
  },
});
const selected = ref(0);
const current = computed(() => requiredSample(views.at(selected.value)));
const initial = new Map([
  ["session-conversation", 1],
  ["session-timeline", 1],
  ["run-detail", 2],
]);
const rowIndex = ref(initial.get(current.value.screen) ?? 0);
watch(current, (view) => {
  rowIndex.value = initial.get(view.screen) ?? 0;
});
const destination = computed(() => {
  const { screen, record } = current.value;
  const turn =
    screen === "session-conversation" ? "/turn-" + (rowIndex.value + 1) : "";
  return "/demo/#" + screen + record + turn;
});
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
  if (manual.value) return;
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
    <div ref="track" class="track" :class="{ manual }">
      <div ref="panel" class="tour-panel" @focusout="schedule">
        <div class="tour-tools">
          <h2 id="tour-title">Inside the Console</h2>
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
            :class="{ reverse: selected % 2 === 1 }"
            role="tabpanel"
            :aria-labelledby="'tour-' + selected"
          >
            <div :key="current.name" class="caption">
              <small>0{{ selected + 1 }} / {{ current.name }}</small>
              <h3>{{ current.title }}</h3>
              <p>{{ current.detail }}</p>
              <a :href="destination">{{ current.action }} →</a>
            </div>
            <TourWorkspace
              v-if="sample"
              :key="current.screen"
              v-model="rowIndex"
              class="frame"
              :screen="current.screen"
              :sample="sample"
            />
            <button v-else-if="error" class="frame" @click="refresh()">
              Sample unavailable. Try again
            </button>
            <span v-else class="frame" role="status">Loading sample…</span>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
#tour {
  width: min(92vw, 1640px);
  margin-inline: calc((100% - min(92vw, 1640px)) / 2);
  padding: clamp(28px, 3vw, 54px) 0;
  border-bottom: 1px solid var(--line);
  scroll-margin-top: max(76px, calc(50svh - 410px));
}
h2 {
  font-size: clamp(32px, 3.5vw, 54px);
  line-height: 1.06;
  letter-spacing: -0.052em;
  margin: 0 0 6px;
  font-weight: 560;
}
.track {
  scroll-margin-top: max(76px, calc(50svh - 410px));
}
.tour-panel {
  background: var(--paper);
}
.tour-tools {
  display: flex;
  justify-content: flex-start;
  gap: 1em;
  flex-wrap: wrap;
  padding-bottom: 1em;
  align-items: center;
  min-height: 54px;
}
.tour-tools small,
.caption small {
  font-size: 12px;
}
.tour-tools .scroll-toggle {
  display: none;
  margin-left: auto;
  color: var(--muted);
  font-size: 13px;
}
.tabs {
  display: flex;
  gap: clamp(12px, 2.6vw, 38px);
  border-block: 1px solid var(--line);
}
.tabs button {
  color: var(--muted);
  min-height: 54px;
  font-size: 16px;
  letter-spacing: -0.02em;
  font-weight: 510;
}
.tabs button[aria-selected="true"] {
  box-shadow: inset 0 -2px var(--ink);
  color: var(--ink);
}
#tour-view {
  display: grid;
  grid-template-columns: minmax(0, 30fr) minmax(0, 66fr);
  gap: 4%;
  align-items: center;
  padding: clamp(20px, 2vw, 36px) 0;
}
.caption h3 {
  font-size: clamp(30px, 3.15vw, 48px);
  font-weight: 540;
  line-height: 1.06;
  letter-spacing: -0.05em;
  margin: 16px 0;
}
.caption p {
  font-size: clamp(16px, 1.25vw, 19px);
  line-height: 1.5;
  color: var(--muted);
  margin-bottom: 22px;
}
.caption a {
  text-decoration: underline;
  text-underline-offset: 5px;
  font-weight: 520;
}
@media (min-width: 901px) {
  #tour-view.reverse {
    grid-template-columns: minmax(0, 66fr) minmax(0, 30fr);
  }
  .reverse .frame {
    grid-column: 1;
    grid-row: 1;
  }
  .reverse .caption {
    grid-column: 2;
    grid-row: 1;
  }
}
@media (max-width: 900px) {
  #tour-view {
    grid-template-columns: minmax(0, 1fr);
    gap: 22px;
    padding: 24px 0;
  }
  .caption small {
    display: none;
  }
  .caption h3 {
    margin: 0 0 10px;
    font-size: 28px;
  }
  .caption p {
    font-size: 15px;
    margin: 0 0 10px;
  }
  .tabs {
    gap: 0 20px;
    flex-wrap: wrap;
  }
  .tabs button {
    font-size: 14px;
    min-height: 44px;
  }
}
@media (max-width: 650px) {
  .tour-tools {
    gap: 2px;
  }
  .tour-tools h2 {
    width: 100%;
  }
  .tabs {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 0 6px;
  }
  .tabs button {
    font-size: 13px;
  }
  .tour-tools small {
    font-size: 10px;
    letter-spacing: 0;
  }
  .tour-tools .scroll-toggle {
    font-size: 12px;
  }
}
@media (min-height: 1080px) and (min-width: 1500px) {
  #tour-view {
    padding-block: 52px;
  }
  .tabs button,
  .caption a {
    font-size: 19px;
  }
  .caption p {
    font-size: 21px;
  }
  .caption h3 {
    font-size: 54px;
  }
  .tour-tools {
    padding-bottom: 26px;
  }
}
@media (prefers-reduced-motion: no-preference) and (min-height: 880px) and (min-width: 1160px) {
  .track:not(.manual) {
    display: flow-root;
  }
  .track:not(.manual)::after {
    content: "";
    display: block;
    height: clamp(820px, 105svh, 1250px);
  }
  .track:not(.manual) .tour-panel {
    position: sticky;
    top: max(76px, calc(50svh - 410px));
  }
  .tour-tools .scroll-toggle {
    display: block;
  }
  .caption,
  .frame {
    animation: reveal 0.2s ease-out;
  }
  @keyframes reveal {
    from {
      opacity: 0.65;
      transform: translateY(4px);
    }
  }
}
</style>
