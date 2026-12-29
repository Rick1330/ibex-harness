<script setup lang="ts">
import { definePageMeta, useSeoMeta } from "#imports";
definePageMeta({ layout: false });
useSeoMeta({
  title: "Console guide",
  description:
    "Inspect conversations, trace memory lineage and investigate failed requests in the sample Console.",
});
const paths = [
  [
    "01",
    "Why did the agent use that address?",
    "Follow turn two from the recall candidates to the confirmed reroute.",
    "session-conversation/7c3f9e21/turn-2",
  ],
  [
    "02",
    "Which memory changed?",
    "Compare the new Pine Street address with the superseded record and open the source session.",
    "memory-lineage/2b70d9e3",
  ],
  [
    "03",
    "Why was there no reply?",
    "Open the failed model span and check what the trace captured before the timeout.",
    "run-detail/c41d09aa",
  ],
  [
    "04",
    "Did the evidence arrive?",
    "Compare complete and partial captures, then inspect unsettled deliveries.",
    "evidence",
  ],
];
</script>
<template>
  <div class="marketing">
    <main class="guide">
      <section class="intro">
        <div>
          <small>Product / Console guide</small>
          <h1>What did the<br >agent see?</h1>
          <p>
            Investigate a conversation from the first lookup to the last tool
            call. Explore a local sample workspace without signing in.
          </p>
          <div class="actions">
            <a class="primary" href="/demo/#overview">Open Console demo →</a>
          </div>
        </div>
        <div class="investigations">
          <a
            v-for="[n, title, body, url] in paths"
            :key="n"
            :href="'/demo/#' + url"
            ><code>{{ n }}</code>
            <div>
              <b>{{ title }}</b>
              <p>{{ body }}</p>
            </div>
            ↗</a
          >
        </div>
      </section>
      <ConsoleTour />
      <section class="feature">
        <div>
          <small>Navigation</small>
          <h2>Keep your place.</h2>
          <p>
            Open a record to share its sample link. Use the browser’s Back
            button to return to the previous view.
          </p>
        </div>
        <div>
          <p><kbd>Ctrl K</kbd> Search the sample workspace</p>
          <p><kbd>J</kbd> <kbd>K</kbd> Move between list previews</p>
          <p><kbd>Esc</kbd> Close search or the mobile menu</p>
          <a href="/demo/#memories">Try the memory inspector →</a>
        </div>
      </section>
    </main>
  </div>
</template>
<style scoped>
.intro {
  display: grid;
  grid-template-columns: 1fr 1.1fr;
  gap: 6%;
  align-items: center;
  padding-bottom: 64px;
  border-bottom: 1px solid var(--line);
}
h1 {
  font-size: clamp(44px, 5.4vw, 80px);
  letter-spacing: -0.05em;
}
.investigations a {
  display: flex;
  gap: 18px;
  padding: 22px 0;
  border-top: 1px solid var(--line);
}
.investigations div {
  flex: 1;
}
.investigations p {
  font-size: 15px;
  margin-top: 6px;
}
.investigations b {
  font-size: 19px;
  font-weight: 550;
  letter-spacing: -0.025em;
}
code {
  color: var(--signal);
}
kbd {
  display: inline-block;
  padding: 3px 8px;
  border: 1px solid var(--line);
  background: var(--panel);
  border-radius: 4px;
  font-size: 14px;
}
@media (max-width: 840px) {
  .intro {
    grid-template-columns: 100%;
    gap: 38px;
  }
}
</style>
