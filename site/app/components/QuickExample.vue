<script setup lang="ts">
import { requiredSample, ownValue } from "../data/samples";
import { computed, ref, shallowRef, useAppConfig } from "#imports";
import { quick, docs, repo } from "../data/navigation";
const examples: Record<string, string> = useAppConfig().showcase.examples;
const agents = [
  {
    name: "Claude Code",
    guide:
      "Read the applicable CLAUDE.md and project setup instructions. Summarize the proposed shell commands and their effects before running them.",
  },
  {
    name: "Codex",
    guide:
      "Follow the applicable AGENTS.md files and repository test commands. If sandbox restrictions block a step, report the exact prerequisite and leave the check marked unverified.",
  },
  {
    name: "Cursor",
    guide:
      "Read the applicable project rules in .cursor/rules and the workspace instructions. Use the current workspace and present any edits as a focused diff for review.",
  },
];
const tasks = [
  {
    name: "Start a local sandbox",
    description: "Run Auth and Proxy and verify a mock completion.",
    source: "https://ibexharness.com" + quick,
    body: `Set up IBEX Harness locally in mock mode. Reuse a clean checkout or clone ${repo} into a new directory. Verify Git, Go, Make, Docker Compose, available ports and the target database. Check for conflicting environment overrides without displaying values.

Use the quickstart's isolated development stack. Ask before installing dependencies, running migrations or seeding. Keep IBEX_LLM_MODE=mock. Start Auth before Proxy, wait for readiness, then send the documented synthetic chat request. Confirm HTTP 200 and a valid completion. Explain what this proves and list the commands to stop only the services you started.`,
  },
  {
    name: "Connect an existing app",
    description: "Route one development request through the proxy.",
    source: "https://ibexharness.com" + quick,
    body: `Find this application's OpenAI-compatible chat client. Identify where it sets its endpoint, credentials, headers and timeouts. Show the smallest development-only change that sends a test request to the local IBEX Proxy. If the client or proxy is missing, stop and identify the prerequisite.

Keep production defaults unchanged. Use IBEX_TEST_PAT for bearer authentication and IBEX_TEST_AGENT_ID for X-IBEX-Agent-ID. Verify that the final POST path is /v1/chat/completions without duplicating /v1. Test with a synthetic message in mock mode. Add a focused check that IBEX credentials cannot reach the original provider. Show the changed files and how to revert.`,
  },
  {
    name: "Test memory search",
    description: "Check a read-only MCP connection with sample data.",
    source: "https://ibexharness.com" + docs + "/mcp/memory-server",
    body: `Check whether this workspace supports a local Streamable HTTP MCP client. Read services/mcp-memory/README.md in ${repo} and verify the configured local endpoint, transport and prerequisites. Treat the memory server as provisional. Ask before changing client configuration.

Use an isolated test tenant and a MemoryRead credential supplied locally. Check readiness, connect to /mcp and confirm search_memory is available. Search for a synthetic phrase with limit 1. Use an agent ID only when required by the principal. Do not create memories or print result content. Report the tool status and hit count, distinguishing an empty success from an authorization failure. Show how to remove this connection.`,
  },
];
const agent = shallowRef(requiredSample(agents.at(0)));
const manual = ref(false);
const language = ref("curl");
const copied = ref(-1);
const failed = ref(-1);
const expanded = ref(-1);
const prompts = computed(() =>
  tasks.map((task) =>
    [
      agent.value.guide,
      "Reference: " + task.source,
      task.body,
      "Use only local test data. Keep secrets out of logs, chat, patches and commits. Preserve existing work. Report the checks you actually ran, their results and any blockers.",
    ].join("\n\n"),
  ),
);
let latestCopy: symbol | undefined;
function reset() {
  latestCopy = undefined;
  copied.value = failed.value = expanded.value = -1;
}
async function copy(i: number) {
  const attempt = Symbol();
  latestCopy = attempt;
  const value = manual.value
    ? ownValue(examples, language.value)
    : prompts.value.at(i);
  copied.value = failed.value = -1;
  try {
    await navigator.clipboard.writeText(requiredSample(value));
    if (latestCopy === attempt) copied.value = i;
  } catch (error) {
    if (!(error instanceof Error)) throw error;
    if (latestCopy === attempt) failed.value = expanded.value = i;
  }
}
</script>
<template>
  <section id="quickstart">
    <div class="intro">
      <small>04 / Get started</small>
      <h2>Bring your own<br >coding agent.</h2>
      <p>
        Choose a task and paste its prompt into your agent. You can review each
        step before it changes your workspace.
      </p>
      <NuxtLink :to="quick">Read the quickstart ↗</NuxtLink>
    </div>
    <div class="setup">
      <div class="modes">
        <button
          v-for="item in agents"
          :key="item.name"
          :aria-pressed="!manual && agent === item"
          @click="
            agent = item;
            manual = false;
            reset();
          "
        >
          <SocialMark :name="item.name" />{{ item.name }}
        </button>
        <button
          :aria-pressed="manual"
          @click="
            manual = true;
            reset();
          "
        >
          Manual
        </button>
      </div>
      <template v-if="!manual">
        <div v-for="(task, i) in tasks" :key="task.name" class="task">
          <div class="row">
            <button
              class="expand"
              :aria-expanded="expanded === i"
              :aria-controls="'task-' + i"
              @click="expanded = expanded === i ? -1 : i"
            >
              <svg
                width="16"
                height="16"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                aria-hidden="true"
              >
                <path d="M3 6l5 5 5-5" />
              </svg>
              <span
                >{{ task.name
                }}<span class="desc">{{ task.description }}</span></span
              >
            </button>
            <button
              class="copy"
              :aria-label="'Copy ' + task.name + ' prompt for ' + agent.name"
              @click="copy(i)"
            >
              <svg
                width="15"
                height="15"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                aria-hidden="true"
              >
                <rect x="5" y="5" width="9" height="10" rx="2" />
                <path d="M3 11H2V1h9v2" /></svg
              ><output>{{ copied === i ? "Copied" : "Copy" }}</output>
            </button>
          </div>
          <div v-show="expanded === i" :id="'task-' + i" class="prompt">
            <b>{{ agent.name }} · {{ task.name }}</b>
            <output v-if="failed === i">
              Clipboard unavailable. Select the prompt below to copy it.
            </output>
            <div>{{ prompts[i] }}</div>
          </div>
        </div>
      </template>
      <template v-else>
        <p>
          Start Auth and Proxy with the
          <NuxtLink :to="quick">manual quickstart ↗</NuxtLink>. Set the two test variables
          from the guide before sending this request.
        </p>
        <div class="snippet">
          <div class="switches">
            <button
              v-for="(_, name) in examples"
              :key="name"
              :aria-pressed="name === language"
              @click="
                language = String(name);
                reset();
              "
            >
              {{ name }}</button
            ><button class="copy" @click="copy(0)">
              {{ copied === 0 ? "Copied" : "Copy" }}
            </button>
          </div>
          <pre>{{ examples[language] }}</pre>
          <output v-if="failed === 0" class="note">
            Select the code to copy it manually.
          </output>
        </div>
      </template>
    </div>
  </section>
</template>
<style scoped>
#quickstart {
  display: grid;
  grid-template-columns: 0.85fr 1.55fr;
  gap: 6%;
  padding: var(--section-space, 56px) 0;
  scroll-margin-top: 84px;
  border-bottom: 1px solid var(--line);
}
h2 {
  font:
    570 var(--section-heading, 40px)/1.04 "Geist Variable",
    sans-serif;
  letter-spacing: -0.055em;
  margin: 18px 0;
}
p {
  font-size: 17px;
  line-height: 1.55;
  margin-bottom: 22px;
}
a {
  font-weight: 550;
  color: var(--signal);
}
.setup {
  min-width: 0;
  align-self: start;
  border: 1px solid var(--line);
  background: var(--panel);
  border-radius: 9px;
}
.modes,
.row,
.expand,
.row .copy,
.modes button {
  display: flex;
  align-items: center;
}
.modes {
  gap: 0 24px;
  flex-wrap: wrap;
  padding: 0 22px;
  font-size: 15px;
  color: var(--muted);
  font-weight: 540;
}
.modes button {
  height: 60px;
}
.modes button:last-child {
  margin-left: auto;
}
.modes [aria-pressed="true"] {
  color: var(--ink);
  box-shadow: inset 0 -3px var(--signal);
}
.task,
.setup > p {
  border-top: 1px solid var(--line);
}
.row {
  padding: 19px 22px;
  gap: 12px;
  justify-content: space-between;
}
.expand {
  gap: 14px;
  text-align: left;
  font-weight: 580;
  flex: 1;
  letter-spacing: -0.02em;
}
.expand svg {
  flex: none;
}
.expand[aria-expanded="true"] svg {
  transform: rotate(180deg);
}
.desc {
  display: block;
  color: var(--muted);
  font-size: 14px;
  font-weight: 400;
  letter-spacing: 0;
  margin-top: 3px;
}
.row .copy {
  gap: 6px;
  padding: 0 12px;
  border: 1px solid var(--line);
  background: var(--paper);
  border-radius: 5px;
  font-size: 14px;
  font-weight: 520;
}
.prompt,
.setup > p {
  padding: 20px 24px;
  margin: 0;
  overflow-wrap: anywhere;
  font-size: 15px;
}
.prompt {
  background: var(--paper);
  line-height: 1.62;
  border-top: 1px dashed var(--line);
}
.prompt div {
  white-space: pre-wrap;
  margin-top: 12px;
  user-select: all;
}
@media (max-width: 960px) {
  #quickstart {
    grid-template-columns: 100%;
    gap: 28px;
  }
}
@media (max-width: 600px) {
  .modes {
    display: grid;
    grid-template-columns: 1fr 1fr;
    padding: 0 14px;
    gap: 0 12px;
  }
  .modes button {
    height: 48px;
    font-size: 14px;
  }
  .modes button:last-child {
    margin: 0;
  }
  .row {
    padding: 14px;
    gap: 6px;
  }
  .expand {
    font-size: 15px;
    gap: 7px;
  }
  .row .copy {
    padding: 0 8px;
  }
  .row .copy svg {
    display: none;
  }
  .desc {
    font-size: 13px;
  }
  .prompt {
    padding: 14px;
  }
}
</style>
