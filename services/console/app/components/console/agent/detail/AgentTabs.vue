<script setup lang="ts">
import { nextTick, useId } from "vue"
import type { AgentTabId } from "@/lib/agent-detail"

/**
 * The agent tab row (boards 26–30).
 *
 * The tabs are **routes**, not view switches: each one is a real page a reader can
 * link to, reload and bookmark. They keep the ARIA tabs pattern on top of
 * `<a href>` — `role=tablist` / `role=tab`, `aria-selected`, a roving tabindex —
 * and arrow keys move focus *and* navigate, because with route tabs the selected
 * tab is the page the reader is on.
 */
const props = defineProps<{
  tabs: { id: AgentTabId; label: string; count?: string; ariaLabel?: string }[]
  hrefs: Record<AgentTabId, string>
  active: AgentTabId
}>()

const baseId = useId()
const tabId = (id: AgentTabId): string => `${baseId}-tab-${id}`

async function go(tab: { id: AgentTabId }): Promise<void> {
  await navigateTo(props.hrefs[tab.id])
  await nextTick()
  if (import.meta.client) document.getElementById(tabId(tab.id))?.focus()
}

async function onKeydown(event: KeyboardEvent): Promise<void> {
  const index = props.tabs.findIndex((tab) => tab.id === props.active)
  const move = (delta: number): Promise<void> => {
    const next = props.tabs[(index + delta + props.tabs.length) % props.tabs.length]
    return next ? go(next) : Promise.resolve()
  }
  if (event.key === "ArrowRight") {
    event.preventDefault()
    await move(1)
  } else if (event.key === "ArrowLeft") {
    event.preventDefault()
    await move(-1)
  } else if (event.key === "Home") {
    event.preventDefault()
    const first = props.tabs[0]
    if (first) await go(first)
  } else if (event.key === "End") {
    event.preventDefault()
    const last = props.tabs[props.tabs.length - 1]
    if (last) await go(last)
  }
}
</script>

<template>
  <div
    class="flex flex-none flex-wrap items-stretch gap-0.5 border-b border-line"
    role="tablist"
    aria-label="Agent views"
    @keydown="onKeydown"
  >
    <NuxtLink
      v-for="tab in tabs"
      :id="tabId(tab.id)"
      :key="tab.id"
      :to="hrefs[tab.id]"
      role="tab"
      :aria-selected="tab.id === active"
      :aria-label="tab.ariaLabel"
      :tabindex="tab.id === active ? 0 : -1"
      :data-active="tab.id === active ? 'true' : undefined"
      class="-mb-px flex h-[38px] items-center gap-1.5 rounded-t-sm border-b-2 border-transparent px-3 text-sm text-fg-3 transition-colors hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent aria-selected:border-b-fg-1 aria-selected:text-fg-1"
    >
      <span>{{ tab.label }}</span>
      <span v-if="tab.count !== undefined" class="font-mono text-xs tabular-nums text-fg-3" aria-hidden="true">
        {{ tab.count }}
      </span>
    </NuxtLink>
  </div>
</template>
