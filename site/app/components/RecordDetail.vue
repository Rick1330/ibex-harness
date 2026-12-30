<script setup lang="ts">
import { ownValue, requiredSample } from "../data/samples";
import { computed, ref, shallowRef, useState, watch } from "#imports";
import { type Sample, related, link, title } from "../data/console";
import { exchanges } from "../data/conversations";
import { activity } from "../data/context";
const { page, row } = defineProps<{ page: string; row: Sample }>();
const f = row.fields;
const preview = shallowRef<Sample>();
const order = row.id === "7c3f9e21";
const session = page.startsWith("session-");
const events = session ? activity(row) : [];
const candidates = (index: number) =>
  events.filter((e) => e.turn === index + 1 && e.action !== "Extracted");
const writes = (index: number) =>
  events.filter((e) => e.turn === index + 1 && e.action === "Extracted");
const agent = related("agents", f.Agent)[0];
const directive = related("directives", f.Agent)[0];
const source = related("sessions").find((s) =>
  ownValue(f, "Extracted from")?.includes(s.id),
);
const delivery = related("deliveries").find((d) => d.id === row.id);
const sessionTurns = session && !order ? exchanges(row) : [];
const turns =
  row.id === "7c3f9e21"
    ? [
        [
          title(row),
          "Order #48213 left Hamburg on Thursday and is currently in Leipzig. It is running about two days late.",
          "lookup_order",
          "1.1 s",
          "2",
        ],
        [
          "Can you send it to my office instead? Same address as last time.",
          "Done. I’ve rerouted it to 14 Pine St, Floor 3. New estimate is Wednesday.",
          "reroute_parcel",
          "1.3 s",
          "3",
        ],
        [
          "Thanks. If it’s lost, please refund me to my original card, not store credit.",
          "Understood. I’ll note that you prefer refunds to your original payment method.",
          "Memory written · 8e2c4a1f",
          "1.4 s",
          "4",
        ],
        ["Great, that’s all.", "", "Capture complete", "1.1 s", "3"],
      ]
    : sessionTurns;
const timings = [
  {
    time: "11:46:02",
    query: 38,
    packed: 1684,
    input: "9,412",
    output: "2,204",
    operation: "lookup_order (48213) → in_transit · Leipzig · 212 ms",
  },
  {
    time: "11:46:09",
    query: 41,
    packed: 2310,
    input: "9,840",
    output: "2,371",
    operation: "reroute_parcel (48213, 14 Pine St) → confirmed · Wednesday",
  },
  {
    time: "11:46:17",
    query: 61,
    packed: 3096,
    input: "10,218",
    output: "2,486",
    operation: "Memory written · Refund preference · 11:46:19",
  },
  {
    time: "11:46:24",
    query: 44,
    packed: 2544,
    input: "10,466",
    output: "2,364",
    operation: "Evidence complete · fence 6 · 4 of 4 turns captured",
  },
];
const timing = computed(() => requiredSample(timings.at(current.value)));
function scrollToTurn() {
  document
    .getElementById("turn-" + current.value)
    ?.scrollIntoView({ block: "center" });
}
const find = ref("");
const inspector = ref("Summary");
const display = ref("All");
const shown = computed(() =>
  turns
    .map((value, index) => ({ value, index }))
    .filter(({ value, index }) =>
      [
        ...value,
        order ? timings.at(index)?.operation : "",
        ...candidates(index).map((e) => title(e.memory)),
      ]
        .join(" ")
        .toLowerCase()
        .includes(find.value.trim().toLowerCase()),
    ),
);
const current = useState<number>("turn-" + row.id, () => (order ? 1 : 0));
watch(shown, (items) => {
  if (items.length && !items.some((t) => t.index === current.value))
    current.value = requiredSample(items.at(0)).index;
});
const turn = computed(() => requiredSample(turns.at(current.value)));
</script>
<template>
  <TracePanel v-if="page === 'run-detail'" :row="row" />
  <div v-else class="split">
    <div class="stack">
      <TurnTimeline
        v-if="page === 'session-timeline'"
        v-model="current"
        :session="row.id"
        :turns="turns"
        :events="events"
        :timings="order ? timings : []"
      />
      <template v-else-if="page === 'session-conversation'">
        <div class="tools transcript-controls">
          <b>Transcript</b>
          <input
            v-model="find"
            type="search"
            aria-label="Find in conversation"
            placeholder="Find in conversation…"
          >
          <select
            v-if="turns.length > 1"
            aria-label="Jump to turn"
            :value="current"
            @change="
              current = Number(($event.target as HTMLSelectElement).value);
              find = '';
              nextTick(scrollToTurn);
            "
          >
            <option v-for="(_, i) in turns" :key="i" :value="i">
              Turn {{ i + 1 }}
            </option>
          </select>
          <template v-if="page === 'session-conversation'">
            <button
              v-for="mode in ['All', 'Messages', 'Recall', 'Tools']"
              :key="mode"
              :aria-pressed="display === mode"
              @click="display = mode"
            >
              {{ mode }}
            </button>
          </template>
        </div>
        <div class="turn-steps">
          <button
            v-for="(_, i) in turns"
            :key="i"
            :aria-label="'Jump to exchange ' + (i + 1)"
            :aria-pressed="current === i"
            @click="
              current = i;
              find = '';
              nextTick(scrollToTurn);
            "
          >
            <b>T{{ i + 1 }}</b>
            {{
              turns[i]?.[2] === "none"
                ? "Message"
                : turns[i]?.[2]?.split(" · ")[0]
            }}
          </button>
        </div>
        <p v-if="!shown.length">
          No matching turns. <button @click="find = ''">Clear search</button>
        </p>
        <button
          v-for="{ value: t, index: i } in shown"
          :id="'turn-' + i"
          :key="i"
          class="turn transcript"
          :aria-pressed="current === i"
          :class="{ chosen: i === current }"
          @focus="current = i"
          @mouseenter="current = i"
          @click="current = i"
        >
          <span class="turn-head"
            ><strong>{{
              turns.length > 1 ? "Turn " + (i + 1) : "Session"
            }}</strong
            ><small>{{
              order ? timings[i]?.time + " · " + t[3] : f.When + " · " + f.Agent
            }}</small></span
          >
          <span
            v-if="['All', 'Messages'].includes(display)"
            class="message user-message"
            ><b
              >User <code>{{ f.User }}</code></b
            >{{ t[0] }}</span
          >
          <span
            v-if="
              ['All', 'Recall'].includes(display) &&
              (order ||
                display === 'Recall' ||
                events.some((e) => e.turn === i + 1))
            "
            class="recall"
            ><template v-if="order">↳ Recall · {{ t[4] }} memories</template
            ><template
              v-for="e in events.filter((item) => item.turn === i + 1)"
              v-else
              :key="e.memory.id"
              >↳ {{ e.action }} · {{ title(e.memory) }}
            </template>
            <span v-if="order">
              · {{ timings[i]?.packed }} tokens packed ·
              {{ timings[i]?.query }} ms</span
            >
            <span
              v-if="
                !order &&
                display === 'Recall' &&
                !events.some((e) => e.turn === i + 1)
              "
              >No linked memory on this turn.</span
            ><span v-if="order && candidates(i).length" class="recall-names">{{
              candidates(i)
                .filter((e) => e.action === "Recalled")
                .map((e) => title(e.memory))
                .join(" · ")
            }}</span></span
          >
          <span
            v-if="
              ['All', 'Tools'].includes(display) &&
              (order || t[2] !== 'none' || display === 'Tools')
            "
            class="operation"
            >{{
              order
                ? timings[i]?.operation
                : t[2] === "none"
                  ? "No tool calls"
                  : t[2]
            }}</span
          >
          <span
            v-if="['All', 'Messages'].includes(display) && t[1]"
            class="message"
            ><b
              >{{ t[1].startsWith("(") ? "Session outcome" : f.Agent }}
              <code
                >{{ agent?.fields.Model }}
                <template v-if="order"
                  >· {{ timings[i]?.input }} in /
                  {{ timings[i]?.output }} out</template
                ></code
              ></b
            >{{ t[1] }}</span
          >
        </button></template
      >
      <SessionMemories
        v-else-if="page === 'session-memories'"
        v-model="preview"
        :row="row"
      />
      <a
        v-if="page.startsWith('session-') && row.id === '5e1a7c39'"
        href="#run-detail/c41d09aa"
        class="card"
        >Inspect turn 4 · model timeout →</a
      >
      <article v-if="page === 'session-raw'">
        <h2>Sample metadata</h2>
        <pre>{{
          JSON.stringify(
            {
              ...row,
              turns: turns.map(([user, response, operation], i) => ({
                turn: i + 1,
                user,
                response,
                operation,
                ...(order ? timings[i] : {}),
              })),
            },
            null,
            2,
          )
        }}</pre>
      </article>
      <article v-else-if="page === 'session-evidence'">
        <h2>Capture and delivery</h2>
        <template v-if="row.id === '7c3f9e21'">
          <p>Complete · 4 of 4 turns captured · fence 6</p>
          <div class="lane">
            <span
              v-for="stage in [
                'Capture',
                'Outbox',
                'Relay',
                'ClickHouse',
                'Qdrant',
              ]"
              :key="stage"
              >✓ {{ stage }}</span
            >
          </div>
          <FieldList
            :fields="{
              'Capture policy': 'Full content · agent override',
              'Last sequence': '48,213',
              Retention: '21 Dec 2026',
              'Legal hold': 'Inactive',
              'Content reveals': '2',
            }"
          />
          <a href="#audit-log">Inspect audit log →</a>
        </template>
        <template v-else-if="delivery"
          ><FieldList :fields="delivery.fields" /><a
            :href="link('deliveries', delivery)"
            >Inspect delivery →</a
          ></template
        >
        <template v-else
          ><h3>Conversation record</h3>
          <FieldList
            :fields="{
              Session: row.id,
              Agent: f.Agent!,
              Status: f.Status!,
              Turns: f.Turns!,
              Tools: f.Tools!,
            }"
          />
          <p>
            No downstream delivery receipt is attached to this fixture.
          </p></template
        >
      </article>
      <article v-else-if="page.startsWith('memory-')">
        <template v-if="page === 'memory-retrievals'"
          ><h2>{{ f.Retrieved }} retrievals</h2>
          <MemoryContext :row="row" :mode="page"
        /></template>
        <MemoryLineage v-else-if="page === 'memory-lineage'" :row="row" />
        <template v-else-if="page === 'memory-evidence'"
          ><h2>Source evidence</h2>
          <p>{{ f["Extracted from"] }} · Confidence {{ f.Confidence }}</p>
          <a v-if="source" :href="'#session-evidence/' + source.id"
            >Inspect capture →</a
          ></template
        >
        <template v-else
          ><h2>{{ f.Category }} · {{ f.Tags }}</h2>
          <template v-if="row.id === '8e2c4a1f'"
            ><h3>Lifecycle</h3>
            <FieldList
              :fields="{
                '21 Nov · 11:46': 'Inserted from turn 3',
                '21 Nov · 11:47': 'Confidence increased from 0.88 to 0.92',
                '21 Nov · 11:48': 'Pinned by refund preference rule',
              }"
            />
            <FieldList
              :fields="{
                Extractor: 'extract_v2 · gpt-4.1-mini',
                'Extracted at': '11:46:19 UTC',
                'Nearest match': '0.81 · below merge threshold 0.88',
              }"
            />
          </template>
          <p>
            Created {{ f.Created }} · Retrieved {{ f.Retrieved }} times
          </p></template
        >
        <MemoryContext
          v-if="!['memory-retrievals', 'memory-lineage'].includes(page)"
          :row="row"
          :mode="page"
        />
        <a v-if="source" class="card" :href="link('sessions', source)"
          >Source session · {{ title(source) }} →</a
        >
      </article>
      <article v-else-if="page === 'agent-detail'" class="agent-behavior">
        <h2>Behavior · {{ f.Model }}</h2>
        <div class="summary-grid agent-kpis">
          <div
            v-for="name in [
              'Sessions, 24 h',
              'Error rate',
              'Latency p95',
              'Memories',
              'Tokens',
              'Last',
            ]"
            :key="name"
          >
            <small>{{ name }}</small
            ><strong>{{ f[name] }}</strong>
          </div>
        </div>
        <ActivityChart
          v-if="row.id === 'support-concierge'"
          kind="sessions"
          :agent="f.Agent"
        />
        <h3>Recent traces</h3>
        <a
          v-for="trace in related('explore', f.Agent)"
          :key="trace.id"
          class="event"
          :href="link('explore', trace)"
          ><code>{{ trace.id }}</code
          >{{ trace.fields.Duration }} · {{ trace.fields.Evidence
          }}<span class="push">{{ trace.fields.At }}</span></a
        >
        <h3>Memory inventory</h3>
        <a class="event" :href="'#agent-memories/' + row.id"
          >{{ f.Memories }} memories ·
          {{ related("memories", f.Agent).length }} linked samples →</a
        >
        <a :href="'#agent-sessions/' + row.id"
          >Inspect {{ related("sessions", f.Agent).length }} sample sessions
          →</a
        >
      </article>
      <article v-else-if="page === 'agent-config'">
        <h2>Model configuration</h2>
        <FieldList
          :fields="{
            Provider: f.Provider!,
            Model: f.Model!,
            Directive: f['Dir.']!,
          }"
        />
      </article>
      <article
        v-else-if="
          directive && ['directive-detail', 'agent-directive'].includes(page)
        "
      >
        <h2>
          Directive {{ directive.fields.Live }} ·
          {{ directive.fields.Injection }}
        </h2>
        <template v-if="row.id === 'support-concierge'"
          ><p>
            Always confirm the order number before any refund. Refund to the
            original payment method unless the customer asks otherwise. Escalate
            chargebacks over $500 to a human reviewer.
          </p>
          <details>
            <summary>Version history</summary>
            <p>v4 · Tightened refund and escalation wording</p>
            <p>v3 · Added address confirmation</p>
            <p>v2 · Shorter greeting</p>
            <p>v1 · Initial</p>
          </details></template
        >
        <FieldList :fields="directive.fields" />
      </article>
    </div>
    <article class="inspector">
      <template
        v-if="['session-conversation', 'session-timeline'].includes(page)"
      >
        <small
          >{{
            turns.length > 1 ? "Turn " + (current + 1) : "Session"
          }}
          inspector</small
        >
        <h2>{{ turn[2] === "none" ? "Conversation" : turn[2] }}</h2>
        <div class="tools shortcuts">
          <button
            v-for="mode in order
              ? ['Summary', 'Recall', 'Request', 'Response', 'Evidence']
              : ['Summary', 'Recall', 'Request', 'Response']"
            :key="mode"
            :aria-pressed="inspector === mode"
            @click="inspector = mode"
          >
            {{ mode }}
          </button>
        </div>
        <template v-if="order && inspector === 'Evidence'">
          <h3>Capture complete</h3>
          <p>Turn {{ current + 1 }} · fence 6 · content retained</p>
          <a :href="'#session-evidence/' + row.id"
            >Inspect capture and delivery →</a
          >
        </template>
        <template v-else-if="inspector === 'Response'"
          ><h3>Assistant</h3>
          <p>{{ turn[1] || "The user ended the conversation." }}</p>
          <code v-if="order">{{ timing.operation }}</code></template
        >
        <template v-else>
          <FieldList
            v-if="inspector === 'Summary'"
            :fields="
              order
                ? {
                    Model: agent?.fields.Model + ' · ' + agent?.fields.Provider,
                    Latency: turn[3]!,
                    Tokens: timing.input + ' in / ' + timing.output + ' out',
                    Directive: 'v4 · system first',
                    Recall: turn[4] + ' packed of 12 candidates',
                    Tools: current < 2 ? turn[2] + ' · ok' : 'No tool calls',
                  }
                : {
                    Model: agent?.fields.Model || '—',
                    'Session latency': f.Latency!,
                    'Session tokens': f.Tokens!,
                    Turns: f.Turns!,
                    Tools: f.Tools!,
                    Activity: f['Recall / writes']!,
                  }
            "
          />
          <template
            v-if="
              inspector !== 'Request' &&
              (order || candidates(current).length || writes(current).length)
            "
          >
            <h3>Recall candidates</h3>
            <small v-if="order"
              >{{ timing.packed }} / 4,096 tokens · {{ timing.query }} ms ·
              threshold 0.60</small
            >
            <a
              v-for="e in candidates(current)"
              :key="e.memory.id"
              class="candidate"
              :class="{ excluded: e.action === 'Excluded' }"
              :href="link('memories', e.memory)"
            >
              <span
                >{{ e.action === "Excluded" ? "–" : "✓" }}
                {{ title(e.memory) }}</span
              ><b>{{ e.score }}</b></a
            >
            <p v-if="order && !candidates(current).length">
              The capture records the packed token count without individual
              scores.
            </p>
            <a
              v-for="e in writes(current)"
              :key="e.memory.id"
              class="related-link"
              :href="link('memories', e.memory)"
              >Written · {{ title(e.memory) }} →</a
            >
          </template>
          <p v-else-if="inspector === 'Recall'">
            No memory linked to this turn. Open the Memories tab for session
            activity.
          </p>
          <template v-if="inspector !== 'Recall'">
            <h3>{{ order ? "Request sent to model" : "User message" }}</h3>
            <template v-if="order"
              ><small
                >System · {{ f.Agent }} · {{ turn[4] }} memories injected</small
              ></template
            >
            <blockquote>{{ turn[0] }}</blockquote>
            <code v-if="order">{{ timing.operation }}</code>
          </template>
        </template>
      </template>
      <template v-else-if="page === 'session-memories' && preview"
        ><small>Selected memory · {{ preview.id }}</small>
        <h2>{{ title(preview) }}</h2>
        <MemoryContext :row="preview" /><a
          class="related-link"
          :href="link('memory-lineage', preview)"
          >Inspect lineage →</a
        ></template
      >
      <template v-else-if="page === 'memory-lineage'"
        ><h2>Retrieval history</h2>
        <FieldList
          :fields="{
            Status: f.Status!,
            Confidence: f.Confidence!,
            Retrieved: f.Retrieved!,
          }" /><MemoryContext :row="row" mode="memory-retrievals"
      /></template>
      <template v-else-if="page.startsWith('agent-')">
        <small>Related records</small>
        <h2>{{ f.Agent }}</h2>
        <a
          v-for="s in related('sessions', f.Agent)"
          :key="s.id"
          class="event"
          :href="link('sessions', s, row.id)"
          >{{ title(s) }}</a
        >
        <p v-if="!related('sessions', f.Agent).length">
          No sample sessions for this agent.
        </p>
        <a v-if="directive" class="event" :href="link('directives', directive)"
          >Directive {{ directive.fields.Live }} →</a
        >
      </template>
      <template v-else
        ><small>Record details</small>
        <h2>{{ f.Agent }}</h2>
        <FieldList :fields="f"
      /></template>
      <a
        v-if="agent && !page.startsWith('agent-')"
        class="related-link"
        :href="link('agents', agent)"
        >Open {{ f.Agent }} →</a
      >
    </article>
  </div>
</template>

<style scoped>
.console .turn-steps {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(140px, 100%), 1fr));
  gap: 6px;
  padding-bottom: 3px;
}
.turn-steps button {
  font-size: 12px;
  white-space: normal;
  overflow-wrap: anywhere;
  min-height: 36px;
}
.turn-steps b {
  margin-right: 6px;
}
.agent-behavior {
  container-type: inline-size;
}
.console .agent-kpis {
  grid-auto-flow: row;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
@container (min-width: 830px) {
  .console .agent-kpis {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }
}
@container (max-width: 399px) {
  .console .agent-kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.console .transcript {
  border-radius: 6px;
  position: relative;
}
.console .transcript .message {
  padding: 4px 8px 4px 42px;
  position: relative;
  line-height: 1.6;
}
.message:before {
  content: "AI";
  position: absolute;
  left: 0;
  top: 5px;
  background: var(--ix-overlay);
  padding: 6px;
  border-radius: 6px;
  width: 29px;
  text-align: center;
  font:
    11px "Geist Mono Variable",
    monospace;
  box-sizing: border-box;
}
.user-message:before {
  content: "U";
  background: var(--ix-line);
}
.console .transcript .recall,
.console .transcript .operation {
  margin: 9px 16px 9px 55px;
  padding: 9px 12px;
  max-width: calc(100% - 72px);
  border: var(--rule);
  border-radius: 6px;
  background: var(--ix-canvas);
}
.console .transcript .operation {
  width: auto;
}
.console .transcript .turn-head {
  padding: 10px 16px;
}
@media (max-width: 600px) {
  .console .transcript .recall,
  .console .transcript .operation {
    margin: 6px 10px;
    max-width: none;
  }
}
.duration {
  background: var(--ice);
  min-width: 3px;
  height: 7px;
  border-radius: 2px;
  margin-top: 8px;
}
</style>
