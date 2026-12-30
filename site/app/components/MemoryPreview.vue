<script setup lang="ts">
import { computed, ref } from '#imports'
import { requiredSample } from '../data/samples'

const stages = [
  { name: 'Source turn', note: 'Turn 3 · Support Concierge recorded the customer’s exact words.', link: 'session-conversation/7c3f9e21/turn-3', action: 'Read conversation' },
  { name: 'Memory saved', note: 'Confirmed on 21 Nov · Confidence rose from 0.88 to 0.92.', link: 'memory-lineage/8e2c4a1f', action: 'View lineage' },
  { name: 'Packed into context', note: 'Relevance 0.82 · The preference fit the available context budget.', link: 'memory-retrievals/8e2c4a1f', action: 'Inspect retrievals' },
]
const selected = ref(1)
const paused = ref(false)
const current = computed(() => requiredSample(stages.at(selected.value)))
</script>

<template>
  <section id="sample-memory" :style="{ '--motion': paused ? 'paused' : 'running' }" aria-label="Example of a refund preference across two sessions">
    <div class="assembly">
      <button
        v-for="(stage, i) in stages" :key="stage.name" type="button"
        :aria-pressed="selected === i" :aria-label="stage.name"
        aria-controls="memory-insight" @click="selected = i"
      >
        <span class="label">0{{ i+1 }} &nbsp; {{ stage.name }}</span>
        <span v-if="i === 0" class="sheet source">
          <span class="meta"><span class="user">JD</span> Customer <time>21 Nov</time></span>
          <span class="quote">“If it’s lost, please refund me to <mark>my original card</mark>, not store credit.”</span>
        </span>
        <span v-else-if="i === 1" class="sheet record">
          <span class="meta"><i aria-hidden="true" /> Refund preference <span class="key">8e2c4a1f</span></span>
          <span class="fact">Return funds to the <mark>original payment method.</mark></span>
          <span class="rating"><span class="meter" />0.92 confidence</span>
        </span>
        <span v-else class="sheet output">
          <span class="meta">Model request <span class="key">#47790</span></span>
          <span class="row">Agent directive</span>
          <span class="row packed">↳ Refund to original card</span>
          <span class="row">Current message</span>
        </span>
        <span v-if="i !== 2" class="path" aria-hidden="true"><span class="packet" /></span>
      </button>
    </div>
    <div id="memory-insight">
      <span class="sample">Sample data</span>
      <span aria-live="polite">{{ current.note }}</span>
      <a :href="'/demo/#' + current.link">{{ current.action }} ↗</a>
      <button type="button" class="motion" :aria-label="paused ? 'Play memory animation' : 'Pause memory animation'" @click="paused = !paused">{{ paused ? '▷' : 'Ⅱ' }}</button>
    </div>
  </section>
</template>
<style scoped>
#sample-memory { --wash:color-mix(in srgb,var(--signal) 12%,var(--panel)); max-width:1160px; margin:35px auto 0; text-align:left }
.assembly { --lane:clamp(48px,6vw,96px); display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:var(--lane); position:relative; padding:30px 0 46px }
.assembly::before { content:""; position:absolute; inset:0 -4%; background:radial-gradient(var(--line) 1px,transparent 1px) center/15px 15px; mask-image:linear-gradient(transparent,#000 25%,#000 78%,transparent); pointer-events:none }
.assembly button { display:flex; flex-direction:column; width:100%; align-items:stretch; justify-content:center; position:relative; text-align:left; color:var(--ink) }
.label,.key,.sample,time,.rating { font:12px/1.4 "Geist Mono Variable",monospace; color:var(--muted) }
.label { letter-spacing:.035em; display:block; margin-bottom:12px }
[aria-pressed=true] .label { color:var(--signal) }
.sheet { border-radius:12px; background:var(--panel); border:1px solid var(--line); padding:clamp(16px,1.7vw,25px); display:flex; flex-direction:column; justify-content:center; min-height:202px; box-shadow:0 2px 3px #00000006,0 10px 28px #15132808 }
.assembly button:hover .sheet,[aria-pressed=true] .sheet { border-color:color-mix(in srgb,var(--signal) 55%,var(--line)) }
.meta,.rating { display:flex; align-items:center; gap:9px }
.meta { font-weight:540; font-size:14px; margin-bottom:16px }
.key,time { margin-left:auto }
.user { display:grid; place-items:center; width:26px; height:26px; background:var(--ink); color:var(--paper); font-size:11px; border-radius:50% }
.quote { font-size:clamp(16px,1.35vw,20px); letter-spacing:-.02em; line-height:1.45 }
mark,.packed { color:var(--signal); background:var(--wash); border-radius:3px }
.record { position:relative; box-shadow:0 6px 0 -1px var(--panel),0 6px 0 var(--line),0 12px 0 -1px var(--panel),0 12px 0 var(--line),0 20px 36px #18102d0c }
.record i { width:24px; height:24px; background:var(--mark) center/contain no-repeat }
.fact { font-size:clamp(19px,1.63vw,24px); font-weight:510; letter-spacing:-.035em; line-height:1.23 }
.rating { margin-top:19px; font-size:11px }
.meter { height:5px; flex:1; background:linear-gradient(to right,var(--signal) 92%,var(--line) 92%); border-radius:4px }
.row { display:block; font:13px/1.5 "Geist Mono Variable",monospace; padding:7px 9px; border-top:1px solid var(--line) }
.packed { border:1px solid currentColor }
.path { position:absolute; left:100%; width:var(--lane); height:1px; top:56%; background:var(--line) }
.path::after { position:absolute; content:""; right:4px; width:7px; height:7px; border-top:1px solid var(--muted); border-right:1px solid var(--muted); transform:translateY(-3px) rotate(45deg) }
.packet { display:block; position:absolute; width:7px; height:7px; left:42%; top:-3px; border-radius:50%; background:var(--signal); box-shadow:0 0 0 4px var(--wash) }
#memory-insight { display:flex; align-items:center; gap:20px; padding:18px 0; border-top:1px solid var(--line); font-size:14px; color:var(--muted) }
#memory-insight a { font-weight:540; margin-left:auto; white-space:nowrap; color:var(--ink) }
#memory-insight .motion { border:1px solid var(--line); min-width:34px; min-height:34px; border-radius:50% }
@media(prefers-reduced-motion:no-preference) {
  .packet { animation:send 7s infinite; animation-play-state:var(--motion) }
  button:nth-child(2) .packet { animation-delay:-4s }
  .source mark,.record mark,.packed { animation:select 7s ease-in-out infinite; animation-play-state:var(--motion) }
  .record mark { animation-delay:-4.7s }
  .packed { animation-delay:-1.8s }
}
@keyframes send { 0%,10% { left:0; opacity:0 } 14%,30% { opacity:1 } 36%,100% { left:92%; opacity:0 } }
@keyframes select { 0%,19% { background:color-mix(in srgb,var(--signal) 23%,var(--panel)) } 27%,94% { background:var(--wash) } }
@media(prefers-reduced-motion:reduce) { #sample-memory .motion { display:none } }
@media(max-width:1000px) {
  .assembly { --lane:30px }
  .key { display:none }
  .sheet { min-height:222px; padding:14px }
  .row { padding:7px 4px; font-size:12px }
}
@media(max-width:780px) {
  #sample-memory { margin-top:12px; max-width:490px }
  .assembly { display:flex; flex-direction:column; gap:26px; padding:15px 0 24px }
  .sheet { min-height:0; padding:15px 18px }
  .meta { margin-bottom:8px }
  .label { margin-bottom:6px }
  .key { display:inline }
  .rating { margin-top:12px }
  .path { top:100%; left:50%; width:1px; height:26px }
  .path::after { top:auto; bottom:2px; right:-3px; transform:rotate(135deg) }
  .packet { left:-3px; top:40%; animation-name:down }
  #memory-insight { display:grid; grid-template-columns:1fr auto; gap:7px }
  #memory-insight a { margin:0 }
  #memory-insight > span:not(.sample) { grid-column:1/-1 }
  .motion { grid-row:1; grid-column:2 }
}
@keyframes down { 0%,10% { top:0; opacity:0 } 14%,28% { opacity:1 } 36%,100% { top:85%; opacity:0 } }
</style>
