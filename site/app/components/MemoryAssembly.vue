<template>
  <svg viewBox="0 0 1120 248" fill="none" aria-hidden="true" stroke-linejoin="round" stroke-linecap="round">
    <defs>
      <pattern id="wafer-grid" patternUnits="userSpaceOnUse" width="60" height="30">
        <path d="M0 15 30 0 60 15 30 30Z" stroke="var(--line)" stroke-width=".65" />
      </pattern>
      <path id="chip-top" d="M-112 0 0-56 112 0 0 56Z" />
      <g id="chip">
        <path d="M-112 0V14L0 70 112 14V0L0 56Z" fill="var(--edge)" />
        <path d="M0 56V70L112 14V0Z" fill="#000" opacity=".26" />
        <use href="#chip-top" fill="var(--face)" />
        <path d="M-99 0 0-49 99 0 0 49Z" stroke="var(--rim)" />
        <path v-for="i in 16" :key="i" :d="'M'+(i*5+17)+' '+(54-i*2.5)+'v5'" stroke="var(--rim)" stroke-width="2" />
      </g>
      <g id="page-layer">
        <path d="M-87 0 0-44 87 0V7L0 51 -87 7Z" fill="var(--edge)" />
        <path d="M-87 0 0-44 87 0 0 44Z" fill="var(--face)" stroke="var(--rim)" />
      </g>
    </defs>
    <rect y="10" width="1120" height="235" fill="url(#wafer-grid)" opacity=".65" class="mesh" />
    <g class="wires" stroke="var(--muted)" stroke-width="1.1">
      <path v-for="i in 5" :key="i" :transform="'translate(0,'+i*9+')'" d="M176 109H275L331 81H499M626 81H720L776 109H954" />
      <path class="pulse" d="M176 136H275L331 108H499M626 108H720L776 136H954" />
    </g>
    <g fill="var(--ink)" opacity=".08">
      <path v-for="x in [166,560,954]" :key="x" :transform="'translate('+x+',177)'" d="M-107 0 0-51 107 0 0 52Z" />
    </g>
    <g transform="translate(166 128)">
      <use href="#page-layer" y="33" />
      <use href="#page-layer" y="15" />
      <g class="source">
        <use href="#page-layer" y="-4" />
        <g transform="matrix(1 .5 -1 .5 0 -37)" stroke="var(--edge)" stroke-width="4">
          <path d="M10 14H54M10 25H54M10 36H37" />
          <path d="M10 48H47" stroke="var(--hot)" />
        </g>
      </g>
    </g>
    <g class="packet">
      <path d="M0 0 18-9 36 0V6L18 15 0 6Z" fill="var(--burn)" />
      <path d="M0 0 18-9 36 0 18 9Z" fill="var(--hot)" />
    </g>
    <g transform="translate(560 135)">
      <use href="#chip" y="25" />
      <path d="M-111-25 0 31 111-25V25L0 81-111 25Z" fill="#252e2d" />
      <path d="M0 31 111-25V25L0 81Z" fill="#111a19" />
      <g v-for="y in [0,18,36]" :key="y" :transform="'translate(0,'+y+')'">
        <path d="M-104-20-5 30V42L-104-8Z" fill="#56605e" />
        <path d="M-66 4-44 15" stroke="#c1cfcb" stroke-width="3" />
      </g>
      <g class="drawer">
        <path d="M6 50 105 0 135 15 36 65Z" fill="var(--hot)" />
        <path d="M36 65 135 15V29L36 79Z" fill="var(--burn)" />
        <path d="M6 50 36 65V79L6 64Z" fill="#125650" />
        <path d="M74 53 96 42" stroke="#b1fff0" stroke-width="3" />
      </g>
      <g class="lift">
        <use href="#chip" y="-33" />
        <image href="/brand/ibex-mark-dark.png" width="68" height="68" x="-34" y="-34" transform="matrix(.97 .485 -.97 .485 0 -33)" />
      </g>

    </g>
    <g transform="translate(954 128)">
      <use href="#page-layer" y="33" />
      <use href="#page-layer" y="16" />
      <use href="#page-layer" class="inserted" />
      <g class="lid">
        <use href="#page-layer" y="-18" />
        <g transform="matrix(1 .5 -1 .5 0 -50)" stroke="var(--muted)" stroke-width="2.2">
          <rect x="3" y="10" width="59" height="43" rx="3" />
          <path d="M4 12 33 35 61 12M4 51 23 30M61 51 42 30" />
          <rect x="46" y="13" width="13" height="10" fill="var(--hot)" stroke="none" />
        </g>
      </g>
    </g>
  </svg>
</template>
<style scoped>
svg { display:block; width:100%; --face:#f9f8f3; --edge:#9b9e99; --rim:#bebfb9; --hot:#23b6a3; --burn:#0b7069 }
.mesh { mask-image:radial-gradient(ellipse,#000 22%,transparent 73%) }
.lift { --face:#343835; --edge:#171a19; --rim:#737873 }
.inserted { --face:var(--hot); --edge:var(--burn); --rim:#9aefdd }
.packet { transform:translate(336px,108px) }
.pulse { stroke:var(--hot); stroke-width:3; stroke-dasharray:12 320 }
:global(html[data-theme=dark]) svg { --face:#323835; --rim:#787e79; --edge:#565c58 }
@media (prefers-reduced-motion:no-preference) {
  .drawer,.source,.packet,.inserted,.pulse,.lift,.lid { animation:float 6s ease-in-out infinite; animation-play-state:var(--motion,running) }
  .packet { animation-name:transfer }
  .drawer { animation-name:retrieve }
  .pulse { animation:signal 3s linear infinite; animation-play-state:var(--motion,running) }
  .lift { animation-name:extract }
  .inserted { animation-name:pack }
  .lid { animation-name:open }
}
@keyframes float { 20%,65% { transform:translateY(-14px) } }
@keyframes extract { 25%,45% { transform:translateY(-11px) } }
@keyframes retrieve { 0%,32%,72%,100% { transform:translate(-29px,-14.5px) } 46%,60% { transform:translate(10px,5px) } }
@keyframes open { 57%,87% { transform:translateY(-24px) } }
@keyframes signal { to { stroke-dashoffset:-332 } }
@keyframes transfer {
  0%,10% { transform:translate(163px,136px); opacity:0 }
  14% { opacity:1 }
  22% { transform:translate(256px,136px) }
  28% { transform:translate(314px,108px) }
  41%,52% { transform:translate(540px,108px) }
  65% { transform:translate(702px,108px) }
  72% { transform:translate(758px,136px) }
  82% { opacity:1 }
  86%,100% { transform:translate(933px,136px); opacity:0 }
}
@keyframes pack { 0%,77% { opacity:0; transform:translate(-54px,-4px) } 85%,96% { opacity:1; transform:none } 100% { opacity:0 } }
</style>
