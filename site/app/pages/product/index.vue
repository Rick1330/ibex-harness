<script setup lang="ts">
import { requiredSample } from "../../../shared/samples";
import { definePageMeta, shallowRef, useSeoMeta } from "#imports";
definePageMeta({ layout: false });
useSeoMeta({
  title: "Request lifecycle",
  description:
    "Follow one chat request through authentication, memory retrieval, context assembly and evidence.",
});
const routes = [
  {
    name: "Normal request",
    note: "The proxy verifies the caller. The model receives a directive and the memories that fit.",
    steps: ["Verified", "3 memories", "Forwarded", "Complete"],
    link: "session-conversation/7c3f9e21/turn-2",
    cta: "Inspect the turn",
  },
  {
    name: "Provider timeout",
    note: "The provider times out after recall. The trace preserves the failed call and shows why the capture is partial.",
    steps: ["Verified", "6 candidates", "Timed out", "Partial"],
    link: "run-detail/c41d09aa",
    cta: "Inspect the timeout",
  },
  {
    name: "Missing tenant",
    note: "The credential cannot establish a tenant. The proxy stops before retrieving memory or contacting a provider.",
    steps: ["Denied", "Skipped", "Skipped", "No response"],
    link: "",
    cta: "Read the authentication guide",
  },
];
const selected = shallowRef(requiredSample(routes[0]));
</script>
<template>
  <div>
    <div class="marketing">
      <main class="guide">
        <section class="feature lead">
          <div>
            <small>Product / Request lifecycle</small>
            <h1>Between your agent and the model.</h1>
            <p>
              Keep your chat client. Send its request through IBEX to check
              access, assemble context and follow the response.
            </p>
            <a class="primary" href="#drop-in">Connect a client ↓</a>
          </div>
          <div class="path-panel">
            <div class="sample-label">Illustrative request outcomes</div>
            <div class="choices" aria-label="Illustrative request outcomes">
              <button
                v-for="route in routes"
                :key="route.name"
                :aria-pressed="selected === route"
                @click="selected = route"
              >
                {{ route.name }}
              </button>
            </div>
            <div class="route-map" aria-live="polite">
              <div
                v-for="(name, i) in [
                  'Identity',
                  'Recall',
                  'Model call',
                  'Evidence',
                ]"
                :key="name"
              >
                <b>0{{ i + 1 }}</b
                >{{ name }}<code>{{ selected.steps[i] }}</code>
              </div>
              <p>{{ selected.note }}</p>
              <a
                :href="
                  selected.link
                    ? '/demo/#' + selected.link
                    : '/docs/proxy/authentication'
                "
                >{{ selected.cta }} →</a
              >
            </div>
          </div>
        </section>
        <section class="feature">
          <div>
            <small>01 / Inspect a request</small>
            <h2>What reaches the model?</h2>
            <p>
              Switch between the incoming message, its context budget and the
              trace. These examples use synthetic data.
            </p>
            <a href="/docs/architecture/request-lifecycle"
              >Request architecture ↗</a
            >
          </div>
          <div class="embedded"><LandingConsole /></div>
        </section>
        <RequestStory />
        <section class="feature">
          <div>
            <small>03 / Failure modes</small>
            <h2>When a dependency fails.</h2>
          </div>
          <div>
            <details open>
              <summary>Memory retrieval misses its deadline</summary>
              <p>
                Completed branches can still supply context. If only the
                directive is available, the request can continue with that
                directive alone.
              </p>
              <a href="/docs/context/ranking-and-packing"
                >Read about deadlines →</a
              >
            </details>
            <details>
              <summary>Evidence delivery falls behind</summary>
              <p>
                For governed sessions with evidence configured, IBEX attempts a
                best-effort outbox write after the response. The relay is off by
                default. Check capture and delivery separately.
              </p>
              <a href="/demo/#evidence">Inspect sample captures →</a>
            </details>
            <details>
              <summary>The model call times out</summary>
              <p>
                Compare the trace with the conversation. A missing assistant
                reply and a completed memory lookup can belong to the same turn.
              </p>
              <a href="/product/console">Investigate in the Console guide →</a>
            </details>
          </div>
        </section>
      </main>
    </div>
    <LandingDropIn /><LandingQuickstart />
  </div>
</template>
<style scoped>
.guide {
  padding-top: 0;
}
.lead h1 {
  font-size: clamp(42px, 5vw, 76px);
  letter-spacing: -0.052em;
}
.path-panel {
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  min-width: 0;
}
.sample-label {
  padding: 20px 5% 0;
  font:
    13px "Geist Mono Variable",
    monospace;
  color: var(--muted);
}
.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 22px;
  border-bottom: 1px solid var(--line);
  padding: 8px 5%;
  font-size: 14px;
}
.choices [aria-pressed="true"] {
  box-shadow: inset 0 -2px var(--signal);
}
.route-map {
  padding: 4% 5% 6%;
}
.route-map > div {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 0;
  font-weight: 560;
}
.route-map b,
.route-map code {
  font:
    13px "Geist Mono Variable",
    monospace;
  color: var(--muted);
}
.route-map b {
  border: 1px solid var(--line);
  padding: 6px;
  background: var(--paper);
  border-radius: 4px;
}
.route-map code {
  margin-left: auto;
}
.marketing .route-map p,
details p {
  font-size: 16px;
  margin: 16px 0;
}
details {
  padding: 20px 0;
  border-top: 1px solid var(--line);
}
summary {
  font-size: 18px;
  font-weight: 550;
  cursor: pointer;
}
.embedded {
  min-width: 0;
}
</style>
