<script setup lang="ts">
import { computed, ref } from '#imports'
import { requiredSample } from '../data/samples'

const stages = [
  {
    name: 'Source turn', meta: '7c3f9e21 · T3',
    body: '“If it’s lost, please refund me to my original card, not store credit.”',
    note: 'The customer gives Support Concierge a refund preference.',
    link: 'session-conversation/7c3f9e21/turn-3', action: 'Read conversation',
  },
  {
    name: 'Memory saved', meta: '8e2c4a1f',
    body: 'Prefers refunds to original payment method',
    note: 'Confirmed on 21 Nov. Confidence rose from 0.88 to 0.92.',
    link: 'memory-lineage/8e2c4a1f', action: 'View lineage',
  },
  {
    name: 'Recalled later', meta: '90d4c1b8 · T1',
    body: 'Included in the request for order #47790',
    note: 'The preference scored 0.82 for relevance and fit the available context budget.',
    link: 'memory-retrievals/8e2c4a1f', action: 'Inspect retrievals',
  },
]
const index = ref(1)
const current = computed(() => requiredSample(stages[index.value]))
</script>
<template>
  <section class="preview" aria-label="Explore an example memory">
    <div class="bar"><strong>Memory lineage</strong><span>Sample session</span></div>
    <div class="steps">
      <button v-for="(stage, i) in stages" :key="stage.name" type="button" :aria-pressed="index === i" aria-controls="sample-memory" @click="index = i">
        <span class="node" aria-hidden="true" />
        {{ stage.name }} <code>{{ stage.meta }}</code>
      </button>
    </div>
    <div id="sample-memory">
      <div :key="current.name" aria-live="polite">
        <strong>{{ current.body }}</strong>
        <p>{{ current.note }}</p>
      </div>
      <a :href="'/demo/#' + current.link">{{ current.action }} →</a>
    </div>
  </section>
</template>
<style scoped>
.preview { min-width:0; background:var(--panel); border:1px solid var(--line); border-radius:12px; box-shadow:0 14px 40px #191c1910,0 2px 5px #191c190a; overflow:hidden; font-size:15px }
.bar,button { display:flex; align-items:center; gap:14px }
.bar { justify-content:space-between; padding:18px 5%; border-bottom:1px solid var(--line) }
.bar span,code { font:13px "Geist Mono Variable",monospace; color:var(--muted) }
.steps { padding:18px 4% }
button { width:100%; padding:0 4%; height:50px; border-radius:6px; font-weight:530; cursor:pointer; text-align:left }
button:hover { background:var(--paper) }
button[aria-pressed=true] { background:color-mix(in srgb,var(--ink) 7%,var(--panel)) }
code { margin-left:auto }
.node { position:relative; width:10px; height:10px; border-radius:50%; box-shadow:0 0 0 1px var(--muted); flex:none }
button:not(:last-child) .node::after { content:""; position:absolute; left:4px; top:14px; height:32px; border-left:1px solid var(--line) }
button[aria-pressed=true] .node { background:var(--signal); box-shadow:0 0 0 4px color-mix(in srgb,var(--signal) 15%,transparent) }
#sample-memory { padding:24px 7%; border-top:1px solid var(--line); background:color-mix(in srgb,var(--paper) 60%,var(--panel)) }
#sample-memory div { min-height:135px }
#sample-memory strong { font-size:clamp(20px,1.65vw,26px); line-height:1.2; letter-spacing:-.035em; font-weight:550; display:block; max-width:32ch }
#sample-memory p { font-size:15px; line-height:1.5; margin:12px 0 20px; color:var(--muted) }
#sample-memory a { font-weight:550; text-decoration:underline; text-underline-offset:4px }
@media (max-width:480px) {
  .preview { font-size:14px }
  button,.bar { gap:9px }
  code,.bar span { font-size:11px }
  #sample-memory div { min-height:165px }
}
</style>
