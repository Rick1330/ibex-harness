<script setup lang="ts">
import { onMounted, ref } from "vue"
import { BookOpen, ChevronDown, ExternalLink } from "@lucide/vue"
import { Sidebar, SidebarContent, SidebarFooter, SidebarHeader } from "@/components/ui/sidebar"
import {
  footerNavigation,
  platformTierNavigation,
  shellNavigation,
  type ShellNavGroup,
  type ShellNavItem,
} from "@/lib/navigation"

/**
 * Sidebar, 248px (board 02 `.nav`, spec §4).
 *
 * Groups are collapsible and the open state persists per browser. Groups render
 * open by default except the Platform tier, which stays closed because it is not
 * part of the memory/context console.
 *
 * Reading rules:
 * - the active item is a 2px accent marker plus `raised` and `fg-1`, never colour
 *   alone (the label is also `aria-current="page"`);
 * - a preview item carries the dashed `PREVIEW` pill inside the link, so the
 *   marker is part of the link's accessible name;
 * - the Design group exists only in a development build.
 */
const route = useRoute()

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
 * do not repeat the pill; only the core surfaces carry it, which also keeps the
 * link's accessible name as its label.
 */
function showPreviewPill(group: ShellNavGroup, item: ShellNavItem): boolean {
  return item.availability === "preview" && group.key !== "platform"
}
</script>

<template>
  <Sidebar collapsible="offcanvas" class="console-sidebar">
    <SidebarHeader class="ix-sidebar-brand">
      <NuxtLink
        to="/"
        class="flex min-w-0 items-center gap-2.5 rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        aria-label="IBEX Console overview"
      >
        <span class="ix-logo" aria-hidden="true">
          <span class="ix-logo-letter">I</span>
          <span class="ix-logo-signal" />
        </span>
        <span class="min-w-0">
          <span class="block truncate text-[0.9375rem] leading-[1.125rem] font-semibold tracking-tight text-fg-1">
            IBEX Console
          </span>
          <span class="block truncate text-xs leading-4 text-fg-3">Operator workspace</span>
        </span>
      </NuxtLink>
    </SidebarHeader>

    <SidebarContent class="ix-sidebar-scroll">
      <nav aria-label="Console sections">
        <div v-for="group in groups" :key="group.key" class="ix-nav-group">
          <button
            type="button"
            class="ix-nav-group-toggle"
            :aria-expanded="isOpen(group)"
            :aria-controls="panelId(group)"
            @click="toggleGroup(group)"
          >
            <ChevronDown class="ix-nav-chevron" :size="13" :stroke-width="1.9" aria-hidden="true" />
            <span>{{ group.label }}</span>
            <span v-if="group.key === 'platform'" class="ix-nav-pill">Preview</span>
          </button>
          <ul v-show="isOpen(group)" :id="panelId(group)" class="ix-nav-list">
            <li v-for="item in group.items" :key="item.key">
              <NuxtLink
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
    </SidebarContent>

    <SidebarFooter class="ix-sidebar-footer">
      <p class="ix-sidebar-status">
        <IxDot tone="ok" />
        <span>Local · read-only</span>
      </p>
      <ul class="ix-sidebar-links">
        <li v-for="link in footerNavigation" :key="link.href">
          <a :href="link.href" target="_blank" rel="noreferrer" class="ix-nav-item ix-nav-item-link">
            <BookOpen v-if="link.label === 'Documentation'" :size="17" :stroke-width="1.75" aria-hidden="true" />
            <IxDot v-else tone="ok" />
            <span class="ix-nav-label">{{ link.label.replace(" and ", " & ") }}</span>
            <ExternalLink class="ix-nav-external" :size="14" :stroke-width="1.75" aria-hidden="true" />
          </a>
        </li>
      </ul>
    </SidebarFooter>
  </Sidebar>
</template>

<style scoped>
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
  padding: 0.25rem 0 0.25rem 0;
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
  padding: 0.625rem;
  border-top: 1px solid var(--ix-line-subtle);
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
</style>
