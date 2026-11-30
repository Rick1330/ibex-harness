<script setup lang="ts">
import PlatformSignalTile from "./PlatformSignalTile.vue"
import { PLATFORM_CONTRACT, type PlatformSignal } from "@/lib/platform-view"

/**
 * The six-figure strip (board 38 `.kpis`).
 *
 * A `<dl>` so assistive technology reads label/value pairs; each tile is one
 * term/definition group. The strip stacks at phone width rather than scrolling
 * sideways, which is the rule the mobile shell check enforces.
 */
defineProps<{ signals: PlatformSignal[] }>()
</script>

<template>
  <dl class="grid grid-cols-2 overflow-hidden rounded-[10px] border border-line bg-surface md:grid-cols-3 2xl:grid-cols-6" aria-label="Platform snapshot figures">
    <div v-for="signal in signals" :key="signal.id" class="contents">
      <dt class="sr-only">{{ signal.label }}</dt>
      <dd class="m-0 min-w-0">
        <PlatformSignalTile :signal="signal" :contract="PLATFORM_CONTRACT" />
      </dd>
    </div>
  </dl>
</template>
