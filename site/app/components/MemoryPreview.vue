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
    name: 'Packed into context', meta: '90d4c1b8 · T1',
    body: 'Included in the request for order #47790',
    note: 'The preference scored 0.82 for relevance and fit the available context budget.',
    link: 'memory-retrievals/8e2c4a1f', action: 'Inspect retrievals',
  },
]
const index = ref(1)
const paused = ref(false)
const current = computed(() => requiredSample(stages.at(index.value)))
</script>
<template>
  <section class="preview" aria-label="Explore a sample memory">
    <div class="assembly" :style="{ '--motion': paused ? 'paused' : 'running' }">
      <MemoryAssembly />
    </div>
    <div class="steps">
      <button v-for="(stage, i) in stages" :key="stage.name" type="button" :aria-pressed="index === i" aria-controls="sample-memory" @click="index = i">
        <span>0{{ i + 1 }}</span> {{ stage.name }}
      </button>
    </div>
    <div id="sample-memory">
      <span class="sample">Sample · {{ current.meta }}</span>
      <span aria-live="polite">{{ current.body }} <span class="detail">{{ current.note }}</span></span>
      <a :href="'/demo/#' + current.link">{{ current.action }} ↗</a>
      <button type="button" class="motion" :aria-label="paused ? 'Play memory animation' : 'Pause memory animation'" @click="paused = !paused">{{ paused ? '▷' : 'Ⅱ' }}</button>
    </div>
  </section>
</template>
<style scoped>
.preview { max-width:1120px; margin:0 auto }
.assembly { margin:0 auto; pointer-events:none }
.steps { display:grid; grid-template-columns:30% 40% 30%; margin-top:-14px }
.steps button { font-weight:550; font-size:16px; min-height:44px; color:var(--muted) }
.steps button[aria-pressed=true],.steps button:hover { color:var(--ink); text-decoration:underline; text-underline-offset:6px; text-decoration-color:var(--signal) }
.steps span { font:13px "Geist Mono Variable", monospace; margin-right:5px; color:var(--signal) }
#sample-memory { display:flex; align-items:center; gap:22px; padding:16px 0; margin-top:20px; min-height:96px; border-top:1px solid var(--line); text-align:left; font-size:15px }
.sample { color:var(--muted); font:13px "Geist Mono Variable",monospace; min-width:210px }
.detail { display:block; color:var(--muted); font-size:14px; margin-top:3px }
#sample-memory a { font-weight:540; margin-left:auto; white-space:nowrap }
.preview .motion { border:1px solid var(--line); min-width:34px; min-height:34px; border-radius:50% }
@media (prefers-reduced-motion:reduce) { .preview .motion { display:none } }
@media (max-width:820px) {
  #sample-memory { display:grid; grid-template-columns:1fr auto; gap:8px; min-height:178px }
  #sample-memory a { margin-left:0 }
  #sample-memory > span:not(.sample) { grid-column:1/-1 }
  .motion { grid-row:1; grid-column:2 }
  .steps { margin:0; align-items:start }
  .steps span { display:block; margin:0 }
  .steps button { font-size:14px; line-height:1.35; padding:3px }
}
</style>
