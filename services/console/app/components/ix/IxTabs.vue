<script setup lang="ts">
import type { Component } from "vue"
import { nextTick, ref, useId } from "vue"

/**
 * `IxTabs`: underline tabs with the ARIA tabs pattern (board 02 `.tabs`, spec §10).
 *
 * Roving tabindex: only the selected tab is in the tab order, ArrowLeft/Right
 * move the tab stop, Home/End jump. `Tab` leaves the tab list for the panel,
 * which the page renders and labels with `tabId(value)`.
 *
 * Two activation models, because a tab list is not always a view switch:
 *
 * - `automatic` (the default) selects the tab the arrow keys land on. Correct for
 *   tabs that swap a panel on the same page, and what every list in this console
 *   used before the Evidence tab that owns a route.
 * - `manual` moves focus only; the reader activates with `Enter`/`Space`, which
 *   the button element already does natively. Required when selecting a tab
 *   navigates: the Evidence list's Delivery tab is `/evidence/deliveries`, so
 *   automatic activation navigated on ArrowRight and the focused tab unmounted,
 *   dropping focus to `<body>`.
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
    /**
     * `automatic` selects on arrow-key focus; `manual` requires Enter/Space.
     * Use `manual` when selecting a tab navigates away from this component.
     */
    activation?: "automatic" | "manual"
  }>(),
  { activation: "automatic" },
)

const emit = defineEmits<{ "update:modelValue": [value: string] }>()

const baseId = useId()
const tablist = ref<HTMLElement | null>(null)
/** The tab that holds the roving tab stop while focus is inside the list. */
const focused = ref<string | null>(null)

const tabId = (value: string): string => `${baseId}-tab-${value}`

/** The selected tab, unless the keyboard has moved the tab stop elsewhere. */
const tabStop = (value: string): number => ((focused.value ?? props.modelValue) === value ? 0 : -1)

function select(value: string): void {
  if (value !== props.modelValue) emit("update:modelValue", value)
}

async function focusTab(index: number): Promise<void> {
  const next = props.tabs[(index + props.tabs.length) % props.tabs.length]
  if (!next) return
  if (props.activation === "automatic") select(next.value)
  focused.value = next.value
  await nextTick()
  tablist.value?.querySelector<HTMLElement>(`#${CSS.escape(tabId(next.value))}`)?.focus()
}

/**
 * Leaving the list resets the tab stop, so coming back with `Tab` lands on the
 * selected tab rather than the one the arrows happened to stop on last time.
 */
function onFocusOut(event: FocusEvent): void {
  const next = event.relatedTarget
  if (next instanceof Node && tablist.value?.contains(next)) return
  focused.value = null
}

function onKeydown(event: KeyboardEvent): void {
  const index = props.tabs.findIndex((tab) => tab.value === (focused.value ?? props.modelValue))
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
  <div ref="tablist" class="ix-tabs" role="tablist" :aria-label="label" @keydown="onKeydown" @focusout="onFocusOut">
    <button
      v-for="tab in tabs"
      :id="tabId(tab.value)"
      :key="tab.value"
      type="button"
      role="tab"
      class="ix-tab"
      :aria-selected="tab.value === modelValue"
      :tabindex="tabStop(tab.value)"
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
  flex-wrap: wrap;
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
  color: var(--ix-fg-3);
}

.ix-tabs-trailing {
  display: flex;
  margin-left: auto;
  align-items: center;
  gap: 0.5rem;
}
</style>
