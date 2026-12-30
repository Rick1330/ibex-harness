<script setup lang="ts">
import { computed, nextTick, ref } from '#imports'
import { copyExample } from '~/utils/siteInteractions'
import { nextTabIndex } from '~/utils/tabNavigation'
import { requiredSample } from '~/data/samples'

const views = [
  {
    label: 'Request',
    title: 'An order without an address',
    text: 'The customer refers to an earlier delivery. The latest message alone doesn’t tell Support Concierge where to send the parcel.',
    link: 'session-conversation/7c3f9e21/turn-2',
    action: 'Read turn 2',
    rows: [['Agent', 'Support Concierge'], ['Order', '#48213'], ['Model', 'gpt-4.1']],
  },
  {
    label: 'Context',
    title: 'One active office address',
    text: 'The current office address fits alongside two contact preferences. The old address stays out of the model request.',
    link: 'memory-lineage/2b70d9e3',
    action: 'Follow the memory',
    rows: [['Included', '14 Pine St, Floor 3'], ['Included', 'Email and SMS preferences'], ['Superseded', '9 Harbor Road']],
  },
  {
    label: 'Trace',
    title: 'From recall to reroute',
    text: 'The agent uses the selected address to reroute the parcel. Check capture separately to see whether the evidence was saved.',
    link: 'session-timeline/7c3f9e21',
    action: 'Inspect the timeline',
    rows: [['memory.recall', '41 ms'], ['reroute_parcel', 'Delivery on Wednesday'], ['trace.write', 'Best effort']],
  },
]
const example = [
  'curl http://localhost:8080/v1/chat/completions',
  '-H "Authorization: Bearer $IBEX_TEST_PAT"',
  '-H "X-IBEX-Agent-ID: $IBEX_TEST_AGENT_ID"',
  '-H "Content-Type: application/json"',
  `-d '{"model":"gpt-4o","messages":[{"role":"user","content":"Can you send it to my office instead? Same address as last time."}]}'`,
].join(' ')
const selected = ref(0)
const current = computed(() => requiredSample(views.at(selected.value)))
const copyState = ref('Copy request')
const tabs = ref<HTMLButtonElement[]>([])
function select(index: number) {
  selected.value = index
  copyState.value = 'Copy request'
  nextTick(() => { tabs.value.at(index)?.focus() })
}
function move(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  select(nextTabIndex(event.key, selected.value, views.length))
}
function copyRequest() {
  return copyExample(() => navigator.clipboard.writeText(example)).then(status => {
    copyState.value = status
  })
}
</script>
<template>
  <section class="harness-console" aria-labelledby="inspector-title">
    <small>Sample session · 7c3f9e21 · Turn 2 of 4</small>
    <h2 id="inspector-title">Which address did the agent use?</h2>
    <div class="inspector-frame">
      <div role="tablist" aria-label="Request stages" @keydown="move">
        <button
          v-for="(view, index) in views" :id="'stage-' + index" :key="view.label" ref="tabs"
          role="tab" :aria-selected="selected === index" :tabindex="selected === index ? 0 : -1"
          aria-controls="stage-detail" @click="select(index)">{{ view.label }}</button>
      </div>
      <div id="stage-detail" role="tabpanel" :aria-labelledby="'stage-' + selected">
        <div>
          <h3>{{ current.title }}</h3>
          <p>{{ current.text }}</p>
          <a :href="'/demo/#' + current.link">{{ current.action }} →</a>
        </div>
        <div class="record">
          <template v-if="selected === 0">
            <code>POST /v1/chat/completions</code>
            <blockquote>“Can you send it to my office instead? Same address as last time.”</blockquote>
          </template>
          <template v-else-if="selected === 1">
            <code>2,310 / 4,096 context tokens</code>
            <meter value="2310" max="4096" aria-label="Context tokens used" />
          </template>
          <code v-else>Support Concierge · Order #48213</code>
          <dl>
            <div v-for="row in current.rows" :key="row[1]">
              <dt>{{ row[0] }}</dt><dd>{{ row[1] }}</dd>
            </div>
          </dl>
          <template v-if="selected === 0">
            <button class="console-copy" :aria-label="copyState === 'Copied' ? 'Request example copied' : copyState" @click="copyRequest">{{ copyState }}</button>
            <pre v-if="copyState === 'Copy failed'">{{ example }}</pre>
          </template>
        </div>
      </div>
    </div>
    <p class="sample-note">Synthetic records. The local example uses the mock provider’s gpt-4o model. Your local data determines recall.</p>
  </section>
</template>
<style scoped>
.harness-console { padding: clamp(40px,6vw,88px) 0; border-top: 1px solid var(--line) }
.inspector-frame { margin-top: 30px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; overflow: hidden }
[role=tablist] { display:flex; border-bottom: 1px solid var(--line); padding-inline: 3% }
button { cursor:pointer; padding: 14px 3%; color:var(--muted); font-size:14px }
[aria-selected=true] { color:var(--ink); box-shadow:inset 0 -2px var(--signal) }
[role=tabpanel] { display:grid; grid-template-columns: 4fr 5fr; gap:6%; padding:5%; align-items:center; min-height:410px }
h3 { font-size: clamp(24px,3vw,36px); letter-spacing: -.035em; line-height:1.1 }
.record { padding: clamp(16px,2vw,30px); border:1px solid var(--line); background:var(--paper); border-radius:6px; overflow-wrap:anywhere; min-width:0 }
blockquote { font: 22px/1.35 Georgia,serif; margin:18px 0 }
dl div { display:flex; justify-content:space-between; gap:16px; border-top:1px solid var(--line); padding:10px 0; font-size:14px }
dt { color:var(--muted) }
dd { text-align:right }
meter { width:100%; display:block; margin:16px 0; height:18px }
meter::-webkit-meter-optimum-value { background:#48796e }
.console-copy { border:1px solid var(--line); border-radius:5px; padding:6px 12px; margin-top:12px }
pre { white-space:pre-wrap; font-size:13px }
.harness-console .sample-note { font-size:13px; margin:14px 0 0; color:var(--muted) }
h2 { font-size:clamp(34px,3.7vw,58px); line-height:1.06; letter-spacing:-.05em; font-weight:570; margin:18px 0 }
h3 + p { margin:18px 0 24px; font-size:18px; line-height:1.55 }
.harness-console a { color:var(--signal); font-weight:550 }
@media (max-width:760px) {
  [role=tabpanel] { grid-template-columns:minmax(0,1fr); gap:24px }
  [role=tab] { flex:1 }
}
</style>
