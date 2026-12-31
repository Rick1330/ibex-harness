<script setup lang="ts">
import { onMounted, ref } from "vue"
import { BookOpen, ChevronDown, ExternalLink } from "@lucide/vue"
import {
  footerNavigation,
  platformTierNavigation,
  shellNavigation,
  type ShellNavGroup,
  type ShellNavItem,
} from "@/lib/navigation"
import { useBreakpoint } from "@/composables/useBreakpoint"

/**
 * The sidebar's content: brand, section groups, footer links.
 *
 * Board 94 gives this one drawing at three widths, so the *content* is written
 * once and the *chrome* (`AppSidebar`) decides whether it sits in a column, an
 * icon rail, or an overlay sheet:
 *
 * - ≥1536: labels, collapsible groups, the preview pill;
 * - 1280–1535: an icon rail. The label stays in the accessibility tree as the
 *   link's name (`sr-only`), the preview pill stays in the name too, and a
 *   tooltip restores the visible name on hover and on keyboard focus. Groups
 *   become separators and every item is reachable regardless of the persisted
 *   group state, so a collapsed group can never hide a page behind a rail.
 *
 * Reading rules are unchanged: the active item is a 2px accent marker plus
 * `raised`/`fg-1`, never colour alone, and `aria-current="page"` carries it.
 */
const route = useRoute()
const { isRail } = useBreakpoint()

const STORAGE_KEY = "ibex-console-nav-groups"

const groups: ShellNavGroup[] = [...shellNavigation, platformTierNavigation]

const openState = ref<Record<string, boolean>>(
  Object.fromEntries(groups.map((group) => [group.key, group.defaultOpen])),
)

onMounted(() => {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (!stored) return
    const parsed = JSON.parse(stored) as Record<string, unknown>
    const next = { ...openState.value }
    for (const group of groups) {
      if (typeof parsed[group.key] === "boolean") next[group.key] = parsed[group.key] as boolean
    }
    openState.value = next
  } catch {
    // A blocked or corrupt store keeps the defaults; state is a preference, not data.
  }
})

function isOpen(group: ShellNavGroup): boolean {
  return openState.value[group.key] ?? group.defaultOpen
}

/**
 * The persisted state applies in every mode. In the rail the header is a
 * separator that still toggles its group, so a collapsed group is never a dead
 * end — the control that closed it is the control that reopens it.
 */
function isListVisible(group: ShellNavGroup): boolean {
  return isOpen(group)
}

function toggleGroup(group: ShellNavGroup): void {
  openState.value = { ...openState.value, [group.key]: !isOpen(group) }
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(openState.value))
  } catch {
    // Ignore: the toggle still works for this page view.
  }
}

function isActive(to: string): boolean {
  if (to === "/") return route.path === "/"
  return route.path === to || route.path.startsWith(`${to}/`)
}

const panelId = (group: ShellNavGroup): string => `ix-nav-group-${group.key}`

/**
 * The Platform tier group is already marked preview in its header, so its items
 * do not repeat the pill; only the core surfaces carry it.
 */
function showPreviewPill(group: ShellNavGroup, item: ShellNavItem): boolean {
  return item.availability === "preview" && group.key !== "platform"
}

/** Footer labels stay in the accessibility tree in the rail, like the nav. */
const footerLabel = (label: string): string => label.replace(" and ", " & ")
</script>

<template>
  <div class="ix-nav-content">
    <div class="ix-sidebar-brand">
      <NuxtLink
        to="/"
        class="flex min-w-0 items-center gap-2.5 rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        aria-label="IBEX Console overview"
      >
        <span class="ix-logo" aria-hidden="true">
          <span class="ix-logo-letter">I</span>
          <span class="ix-logo-signal" />
        </span>
        <span class="min-w-0" :class="isRail ? 'sr-only' : undefined">
          <span class="block truncate text-[0.9375rem] leading-[1.125rem] font-semibold tracking-tight text-fg-1">
            IBEX Console
          </span>
          <span class="block truncate text-xs leading-4 text-fg-3">Operator workspace</span>
        </span>
      </NuxtLink>
    </div>

    <nav class="ix-sidebar-scroll" aria-label="Console sections">
      <div v-for="group in groups" :key="group.key" class="ix-nav-group">
        <!--
          Board 94 "1280": in the rail the group header becomes a separator that
          is still the group's own toggle, so a group collapsed in the full
          sidebar can be reopened from the rail and the persisted state is never
          a trap. Its name comes from `aria-label`; the rail has no room for the
          label, and the item labels are the links' accessible names.
        -->
        <button
          type="button"
          class="ix-nav-group-toggle"
          :aria-expanded="isOpen(group)"
          :aria-controls="panelId(group)"
          :aria-label="isRail ? `${group.label} group` : undefined"
          @click="toggleGroup(group)"
        >
          <ChevronDown class="ix-nav-chevron" :size="13" :stroke-width="1.9" aria-hidden="true" />
          <span v-if="!isRail">{{ group.label }}</span>
          <span v-if="!isRail && group.key === 'platform'" class="ix-nav-pill">Preview</span>
        </button>

        <ul v-show="isListVisible(group)" :id="panelId(group)" class="ix-nav-list">
          <li v-for="item in group.items" :key="item.key">
            <Tooltip v-if="isRail">
              <TooltipTrigger as-child>
                <NuxtLink
                  :to="item.to"
                  class="ix-nav-item"
                  :data-active="isActive(item.to) ? 'true' : undefined"
                  :aria-current="isActive(item.to) ? 'page' : undefined"
                >
                  <component :is="item.icon" :size="17" :stroke-width="1.75" aria-hidden="true" />
                  <span class="ix-nav-label sr-only">{{ item.label }}</span>
                  <span v-if="showPreviewPill(group, item)" class="ix-nav-pill sr-only">Preview</span>
                </NuxtLink>
              </TooltipTrigger>
              <TooltipContent side="right" :side-offset="8" class="ix-nav-tip">
                {{ item.label }}
              </TooltipContent>
            </Tooltip>
            <NuxtLink
              v-else
              :to="item.to"
              class="ix-nav-item"
              :data-active="isActive(item.to) ? 'true' : undefined"
              :aria-current="isActive(item.to) ? 'page' : undefined"
            >
              <component :is="item.icon" :size="17" :stroke-width="1.75" aria-hidden="true" />
              <span class="ix-nav-label">{{ item.label }}</span>
              <span v-if="showPreviewPill(group, item)" class="ix-nav-pill">Preview</span>
            </NuxtLink>
          </li>
        </ul>
      </div>
    </nav>

    <div class="ix-sidebar-footer">
      <p class="ix-sidebar-status">
        <IxDot tone="ok" />
        <span :class="isRail ? 'sr-only' : undefined">Local · provisional</span>
      </p>
      <ul class="ix-sidebar-links">
        <li v-for="link in footerNavigation" :key="link.href">
          <a
            :href="link.href"
            target="_blank"
            rel="noreferrer"
            class="ix-nav-item ix-nav-item-link"
            :title="isRail ? footerLabel(link.label) : undefined"
          >
            <BookOpen v-if="link.label === 'Documentation'" :size="17" :stroke-width="1.75" aria-hidden="true" />
            <IxDot v-else tone="ok" />
            <span class="ix-nav-label" :class="isRail ? 'sr-only' : undefined">{{ footerLabel(link.label) }}</span>
            <ExternalLink
              class="ix-nav-external"
              :class="isRail ? 'sr-only' : undefined"
              :size="14"
              :stroke-width="1.75"
              aria-hidden="true"
            />
          </a>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.ix-nav-content {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
}

.ix-sidebar-brand {
  padding: 0.875rem 0.625rem 0.5rem;
}

.ix-logo {
  position: relative;
  display: inline-flex;
  width: 1.75rem;
  height: 1.75rem;
  flex: none;
  align-items: center;
  justify-content: center;
  border-radius: 7px;
  background: var(--ix-fg-1);
  color: var(--ix-canvas);
}

.ix-logo-letter {
  font-size: 0.9375rem;
  font-weight: 700;
  line-height: 1;
}

.ix-logo-signal {
  position: absolute;
  top: -2px;
  right: -2px;
  width: 7px;
  height: 7px;
  border-radius: 9999px;
  background: var(--ix-signal);
}

.ix-sidebar-scroll {
  min-height: 0;
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
}

.ix-nav-group {
  padding: 0 0.625rem;
}

.ix-nav-group + .ix-nav-group {
  margin-top: 0.375rem;
}

.ix-nav-group-toggle {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 0.375rem;
  border-radius: 4px;
  padding: 0.875rem 0.625rem 0.3125rem;
  font-size: 0.75rem;
  color: var(--ix-fg-3);
  letter-spacing: 0.02em;
  text-align: left;
}

.ix-nav-group-toggle:hover {
  color: var(--ix-fg-2);
}

.ix-nav-chevron {
  flex: none;
  transition: transform 150ms ease;
}

.ix-nav-group-toggle[aria-expanded="false"] .ix-nav-chevron {
  transform: rotate(-90deg);
}

.ix-nav-pill {
  margin-left: auto;
  flex: none;
  border: 1px dashed var(--ix-line-strong);
  border-radius: 5px;
  padding: 0 0.375rem;
  font-family: var(--font-mono);
  font-size: 0.65625rem;
  line-height: 1.0625rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--ix-fg-3);
}

.ix-nav-list {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin: 0;
  padding: 0.25rem 0;
  list-style: none;
}

.ix-nav-item {
  position: relative;
  display: flex;
  height: 2rem;
  align-items: center;
  gap: 0.625rem;
  border-radius: 7px;
  padding: 0 0.625rem;
  font-size: 0.875rem;
  color: var(--ix-fg-2);
  transition: background-color 120ms ease, color 120ms ease;
}

.ix-nav-item:hover {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}

.ix-nav-item:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}

.ix-nav-item[data-active="true"] {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
  font-weight: 500;
}

.ix-nav-item[data-active="true"]::before {
  content: "";
  position: absolute;
  top: 7px;
  bottom: 7px;
  left: -10px;
  width: 2px;
  border-radius: 2px;
  background: var(--ix-signal);
}

.ix-nav-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ix-sidebar-footer {
  flex: none;
  border-top: 1px solid var(--ix-line-subtle);
  padding: 0.625rem;
}

.ix-sidebar-status {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0 0.625rem 0.5rem;
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--ix-fg-3);
}

.ix-sidebar-links {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.ix-nav-item-link {
  font-size: 0.875rem;
}

.ix-nav-external {
  margin-left: auto;
  flex: none;
  color: var(--ix-fg-3);
}

/*
 * Rail geometry. The mode is a `data-mode` attribute set from the one
 * breakpoint source, so this block carries no pixel media query and cannot
 * disagree with the theme.
 */
:global(.ix-sidebar[data-mode="rail"]) .ix-nav-group,
:global(.ix-sidebar[data-mode="rail"]) .ix-sidebar-footer {
  padding: 0 0.75rem;
}

/* The rail's group header: a separator line that is also the group's toggle. */
:global(.ix-sidebar[data-mode="rail"]) .ix-nav-group-toggle {
  justify-content: center;
  margin: 0.625rem 0.25rem 0.375rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding: 0.375rem 0 0;
}

:global(.ix-sidebar[data-mode="rail"]) .ix-nav-group-toggle .ix-nav-chevron {
  color: var(--ix-fg-3);
}

:global(.ix-sidebar[data-mode="rail"]) .ix-sidebar-brand {
  display: flex;
  justify-content: center;
  padding: 0.875rem 0 0.5rem;
}

:global(.ix-sidebar[data-mode="rail"]) .ix-nav-item {
  height: 2.5rem;
  justify-content: center;
  padding: 0;
  gap: 0;
}

:global(.ix-sidebar[data-mode="rail"]) .ix-nav-item[data-active="true"]::before {
  left: -12px;
}

:global(.ix-sidebar[data-mode="rail"]) .ix-sidebar-status {
  justify-content: center;
  padding: 0 0 0.5rem;
}

.ix-nav-tip {
  font-size: 0.8125rem;
}
</style>
