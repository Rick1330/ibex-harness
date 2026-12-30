<script setup lang="ts">
import { requiredSample } from "../data/samples";
import { definePageMeta, shallowRef, useSeoMeta } from "#imports";
import { socials, repo, quick, releasePage } from "../data/navigation";
definePageMeta({ layout: false });
useSeoMeta({
  title: "Community",
  description:
    "Get local setup help, contribute a fix, or report a security issue privately.",
});
const channels = [
  { name: "GitHub", description: "Source, issues and pull requests" },
  { name: "Discord", description: "Setup help and engineering discussions" },
  { name: "LinkedIn", description: "Project updates" },
  { name: "X", description: "Short announcements" },
] as const;
const actions = [
  {
    name: "Get setup help",
    body: "Share your OS, IBEX version, the quickstart step and a sanitized error. Keep credentials and customer data out of screenshots.",
    links: [
      ["Read the quickstart", quick],
      ["Troubleshoot locally", "/docs/operations/troubleshooting"],
      ["Ask on Discord", socials.Discord],
    ],
  },
  {
    name: "Report a bug",
    body: "Search for an existing issue first. Include a minimal reproduction with synthetic data, expected behavior and the result you observed.",
    links: [
      ["Browse open issues", repo + "/issues"],
      ["Start a bug report", repo + "/issues/new/choose"],
    ],
  },
  {
    name: "Contribute a change",
    body: "Choose an open issue and explain the change you have in mind. Follow the repository guidance and include a test that demonstrates the fix.",
    links: [
      ["Repository guidance", repo + "/blob/main/AGENTS.md"],
      ["Review pull requests", repo + "/pulls"],
      ["Read release notes", releasePage],
    ],
  },
];
const active = shallowRef(requiredSample(actions[0]));
</script>
<template>
  <div class="marketing">
    <main class="guide">
      <section class="feature community-lead">
        <div>
          <small>Community / Open source</small>
          <h1>Build with IBEX.</h1>
          <p>
            Get help with a local deployment, compare implementation choices or
            contribute a fix.
          </p>
          <a class="primary" :href="socials.Discord"
            ><SocialMark name="Discord" /> Join Discord ↗</a
          >
        </div>
        <div class="channels">
          <a
            v-for="item in channels"
            :key="item.name"
            :href="socials[item.name]"
            ><SocialMark :name="item.name" />
            <div>
              {{ item.name }}<span>{{ item.description }}</span>
            </div>
            ↗</a
          >
        </div>
      </section>
      <section class="feature">
        <div>
          <small>Where to start</small>
          <h2>What do you need?</h2>
          <button
            v-for="item in actions"
            :key="item.name"
            :aria-pressed="active === item"
            @click="active = item"
          >
            {{ item.name }} <span>→</span>
          </button>
        </div>
        <div class="answer" aria-live="polite">
          <h3>{{ active.name }}</h3>
          <p>{{ active.body }}</p>
          <a v-for="[label, href] in active.links" :key="href" :href="href"
            >{{ label }} ↗</a
          >
        </div>
      </section>
      <section class="feature">
        <div>
          <small>Security</small>
          <h2>Found a vulnerability?</h2>
        </div>
        <div>
          <p>
            Report it privately through GitHub. Describe the affected component,
            impact and steps to reproduce. Keep secrets and tenant data out of
            the report.
          </p>
          <a :href="repo + '/security/advisories/new'"
            >Report a vulnerability privately ↗</a
          >
        </div>
      </section>
    </main>
  </div>
</template>
<style scoped>
.guide {
  padding-top: 0;
}
.community-lead h1 {
  font-size: clamp(46px, 6vw, 86px);
  letter-spacing: -0.05em;
}
.channels a,
.feature button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 20px;
  padding: 19px 0;
  border-top: 1px solid var(--line);
  font-weight: 550;
}
.marketing .feature .channels a {
  color: var(--ink);
  font-size: 19px;
}
.channels a div {
  flex: 1;
}
.channels :deep(svg) {
  width: 25px;
  height: 25px;
}
.channels span {
  display: block;
  font-weight: 400;
  color: var(--muted);
  font-size: 15px;
}
.feature button {
  justify-content: space-between;
}
.feature button[aria-pressed="true"] {
  text-decoration: underline;
  text-underline-offset: 5px;
  text-decoration-thickness: 2px;
}
.feature button[aria-pressed="false"] span {
  visibility: hidden;
}
.marketing .feature .channels a:hover {
  background: var(--panel);
}
.answer {
  background: var(--panel);
  padding: clamp(20px, 4vw, 46px);
  border: 1px solid var(--line);
  border-radius: 10px;
}
.answer a {
  display: block;
  padding: 8px 0;
}
.answer h3 {
  font-size: 28px;
  letter-spacing: -0.04em;
  font-weight: 560;
  margin-bottom: 16px;
}
</style>
