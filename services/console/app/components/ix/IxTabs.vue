<script setup lang="ts">
import type { Component } from "vue"
import { nextTick, ref, useId } from "vue"

/**
 * `IxTabs`: underline tabs with the ARIA tabs pattern (board 02 `.tabs`, spec §10).
 *
 * Roving tabindex: only the selected tab is in the tab order, ArrowLeft/Right
 * move and select, Home/End jump. `Tab` leaves the tab list for the panel, which
 * the page renders and labels with `tabId(value)`.
 */
export type IxTab = {
  value: string
  label: string
  count?: string | number
  icon?: Component
}

const props = withDefaults(
  defineProps<{
    tabs: IxTab[]
    modelValue: string
    /** Accessible name of the tab list, e.g. "Session views". */
    label: string
  }>(),
  {},
)

const emit = defineEmits<{ "update:modelValue": [value: string] }>()

const baseId = useId()
const tablist = ref<HTMLElement | null>(null)

const tabId = (value: string): string => `${baseId}-tab-${value}`
const panelId = (value: string): string => `${baseId}-panel-${value}`

function select(value: string): void {
  if (value !== props.modelValue) emit("update:modelValue", value)
}

async function focusTab(index: number): Promise<void> {
  const next = props.tabs[(index + props.tabs.length) % props.tabs.length]
  if (!next) return
  select(next.value)
  await nextTick()
  tablist.value?.querySelector<HTMLElement>(`#${CSS.escape(tabId(next.value))}`)?.focus()
}

function onKeydown(event: KeyboardEvent): void {
  const index = props.tabs.findIndex((tab) => tab.value === props.modelValue)
  if (event.key === "ArrowRight") {
    event.preventDefault()
    void focusTab(index + 1)
  } else if (event.key === "ArrowLeft") {
    event.preventDefault()
    void focusTab(index - 1)
  } else if (event.key === "Home") {
    event.preventDefault()
    void focusTab(0)
  } else if (event.key === "End") {
    event.preventDefault()
    void focusTab(props.tabs.length - 1)
  }
}
</script>

<template>
  <div ref="tablist" class="ix-tabs" role="tablist" :aria-label="label" @keydown="onKeydown">
    <button
      v-for="tab in tabs"
      :id="tabId(tab.value)"
      :key="tab.value"
      type="button"
      role="tab"
      class="ix-tab"
      :aria-selected="tab.value === modelValue"
      :aria-controls="panelId(tab.value)"
      :tabindex="tab.value === modelValue ? 0 : -1"
      :data-active="tab.value === modelValue ? 'true' : undefined"
      @click="select(tab.value)"
    >
      <component :is="tab.icon" v-if="tab.icon" :size="14" :stroke-width="1.75" aria-hidden="true" />
      <span>{{ tab.label }}</span>
      <span v-if="tab.count !== undefined" class="ix-tab-count">{{ tab.count }}</span>
    </button>
    <div class="ix-tabs-trailing">
      <slot name="trailing" />
    </div>
  </div>
</template>

<style scoped>
.ix-tabs {
  display: flex;
  flex: none;
  align-items: stretch;
  gap: 2px;
  border-bottom: 1px solid var(--ix-line);
}

.ix-tab {
  display: flex;
  height: var(--ix-tab-height);
  align-items: center;
  gap: 0.4375rem;
  margin-bottom: -1px;
  border-bottom: 2px solid transparent;
  padding: 0 0.75rem;
  font-size: 0.875rem;
  color: var(--ix-fg-3);
  transition: color 120ms ease, border-color 120ms ease;
}

.ix-tab:hover {
  color: var(--ix-fg-1);
}

.ix-tab[data-active="true"] {
  border-bottom-color: var(--ix-fg-1);
  color: var(--ix-fg-1);
}

.ix-tab-count {
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-off);
}

.ix-tabs-trailing {
  display: flex;
  margin-left: auto;
  align-items: center;
  gap: 0.5rem;
}
</style>
