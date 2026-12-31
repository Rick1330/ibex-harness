<script setup lang="ts">
import { computed, ref } from "vue"
import {
  Command,
  Ellipsis,
  Lock,
  LogOut,
  PanelLeft,
  Search,
} from "@lucide/vue"
import { PopoverContent, PopoverRoot, PopoverTrigger } from "reka-ui"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { breadcrumbFor } from "@/lib/navigation"
import { formatUtc } from "@/lib/format"
import { useConsoleChrome } from "@/composables/useConsoleChrome"
import { useBreadcrumbRecord } from "@/composables/useBreadcrumbRecord"
import CommandMenu from "@/components/console/CommandMenu.vue"
import ThemeToggle from "@/components/console/ThemeToggle.vue"
import ContentModeControl from "@/components/console/shell/ContentModeControl.vue"
import LiveTailControl from "@/components/console/shell/LiveTailControl.vue"

/**
 * Top bar, 56px (site Console demo `.crumb`: min-height 56, padding 8px 20px,
 * 13px type; board 94 for the narrow drawings).
 *
 * Left: the navigation control and `Group / Page [/ Object] [/ Tab]` breadcrumbs.
 * Right: the ⌘K search field (340px), the capture-policy chip, the time range, the
 * live tail, the theme control and the org/role chip.
 *
 * Board 94 changes two things:
 *
 * - below 1280 the sidebar is an overlay, so this bar owns the only control that
 *   opens it. From 1280 up the sidebar is always on screen (a rail at 1280), so
 *   the control is not rendered at all rather than rendered and disabled;
 * - below 640 the action cluster collapses into one overflow menu. Nothing is
 *   dropped: the menu carries the same controls, and the org menu (identity and
 *   sign-out) stays separate because it is not an action on the page.
 */
const route = useRoute()
const config = useRuntimeConfig()
const commandMenu = ref<InstanceType<typeof CommandMenu> | null>(null)
const contextState = useOperatorContext()
const context = computed(() => contextState.data.value ?? null)
const chrome = useConsoleChrome()
const record = useBreadcrumbRecord()
const navOpen = useState("console-nav-open", () => false)
const controlsOpen = ref(false)

/**
 * The crumb names a record when the page published a label for exactly this id.
 * The label is the one the page already read; nothing is fetched for the crumb.
 * Otherwise the address-bar id stays, in mono, so the reader can match it to the
 * URL and to the refusal a missing record shows.
 */
const crumb = computed(() => {
  const base = breadcrumbFor(route.path)
  const label = base.objectIsId ? record.labelFor(base.object) : null
  return label ? { ...base, object: label, objectIsId: false } : base
})
const orgInitial = computed(() =>
  (context.value?.org_name ?? "I").slice(0, 1).toUpperCase(),
)

function openCommand(): void {
  commandMenu.value?.open()
}

/**
 * Sign-out is a route, not an in-menu mutation: `/logout` revokes the session
 * family and clears this browser's cookies before returning to the login page.
 */
function signOut(): void {
  void navigateTo("/logout")
}

const range = computed({
  get: () => chrome.range.value,
  set: (value: string) => chrome.setRange(value),
})
</script>

<template>
  <header class="ix-top-bar">
    <div class="compact:hidden">
      <button
        type="button"
        class="ix-top-bar-button"
        aria-label="Toggle Sidebar"
        aria-haspopup="dialog"
        @click="navOpen = true"
      >
        <PanelLeft :size="18" :stroke-width="1.75" aria-hidden="true" />
      </button>
    </div>

    <nav class="ix-crumbs" aria-label="Breadcrumb">
      <ol class="ix-crumbs-list">
        <li class="ix-crumb-group">{{ crumb.group }}</li>
        <li aria-hidden="true" class="ix-crumb-sep">/</li>
        <template v-if="crumb.parent">
          <li class="ix-crumb-page">{{ crumb.parent }}</li>
          <li aria-hidden="true" class="ix-crumb-sep">/</li>
        </template>
        <li
          class="ix-crumb-page"
          :aria-current="!crumb.object && !crumb.tab ? 'page' : undefined"
        >{{ crumb.label }}</li>
        <template v-if="crumb.object">
          <li aria-hidden="true" class="ix-crumb-sep">/</li>
          <li
            class="ix-crumb-object"
            :class="{ 'ix-crumb-object-name': !crumb.objectIsId }"
            :aria-current="!crumb.tab ? 'page' : undefined"
          >{{ crumb.object }}</li>
        </template>
        <template v-if="crumb.tab">
          <li aria-hidden="true" class="ix-crumb-sep">/</li>
          <li class="ix-crumb-page" aria-current="page">{{ crumb.tab }}</li>
        </template>
      </ol>
    </nav>

    <div class="ix-top-bar-actions">
      <div class="hidden phone:block">
        <button type="button" class="ix-command-field" aria-label="Search pages and surfaces" @click="openCommand">
          <Search :size="15" :stroke-width="1.75" aria-hidden="true" />
          <span class="truncate">Search, filter or jump</span>
          <kbd class="ix-kbd"><Command :size="11" :stroke-width="1.9" aria-hidden="true" />K</kbd>
        </button>
      </div>

      <div class="phone:hidden">
        <button type="button" class="ix-top-bar-button" aria-label="Search pages and surfaces" @click="openCommand">
          <Search :size="17" :stroke-width="1.75" aria-hidden="true" />
        </button>
      </div>

      <div class="hidden wide:block">
        <ContentModeControl />
      </div>

      <div class="hidden compact:block">
        <IxTimeRange v-model="range" />
      </div>

      <div class="hidden compact:block">
        <LiveTailControl />
      </div>

      <div class="max-phone:hidden">
        <ThemeToggle />
      </div>

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button type="button" class="ix-org-chip" aria-label="Session and organization menu">
            <span class="ix-org-avatar">{{ orgInitial }}</span>
            <span class="hidden min-w-0 flex-col text-left wide:flex">
              <span class="block max-w-40 truncate text-[0.8125rem] font-medium leading-4">
                {{ context?.org_name ?? "Organization" }}
              </span>
              <AuthRoleChip :role="context?.role" class="block max-w-40 truncate" />
            </span>
          </button>
        </DropdownMenuTrigger>
        <!--
          A `menu` may only own `menuitem`s, separators and groups: the identity
          and provisional session facts are one disabled item rather than loose `div`s, so
          the menu is valid ARIA and the facts are still announced in order.
        -->
        <DropdownMenuContent align="end" class="w-72 p-1.5">
          <DropdownMenuItem
            disabled
            class="pointer-events-none flex-col items-stretch gap-0 px-2 py-1.5 focus:bg-transparent"
          >
            <span class="block text-xs font-semibold text-fg-1">{{ context?.org_name ?? "Organization context" }}</span>
            <span class="mt-0.5 block font-mono text-2xs font-normal text-fg-3">
              {{ context?.org_slug ?? "no verified context" }}
            </span>
            <dl v-if="context" class="mt-1.5 space-y-1.5 text-xs">
              <div class="flex items-center justify-between gap-3">
                <dt class="text-fg-3">Role</dt>
                <dd class="capitalize text-fg-1">{{ context.role ?? "—" }}</dd>
              </div>
              <div class="flex items-center justify-between gap-3">
                <dt class="text-fg-3">Status</dt>
                <dd class="capitalize text-fg-1">{{ context.org_status }}</dd>
              </div>
              <div class="flex items-center justify-between gap-3">
                <dt class="text-fg-3">Verified</dt>
                <dd class="font-mono text-2xs text-fg-1">{{ formatUtc(context.observed_at) }}</dd>
              </div>
            </dl>
            <span v-else class="mt-1.5 block text-xs leading-4 font-normal text-fg-2">
              Organization context is unavailable. No identity is inferred from the URL.
            </span>
            <span class="mt-1.5 flex items-center gap-2 text-xs font-normal text-fg-3">
              <Lock :size="15" :stroke-width="1.75" aria-hidden="true" />
              Provisional session · {{ config.public.ibexEnv }}
            </span>
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem as-child>
            <button type="button" class="flex w-full items-center gap-2" @click="signOut">
              <LogOut :size="15" :stroke-width="1.75" aria-hidden="true" />
              Sign out
            </button>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <!--
        Board 94 "390": the action cluster collapses into one control. It is a
        popover, not a menu: these are display controls (a segmented control, a
        switch, a select), and a `menu` may only own `menuitem`s.
      -->
      <div class="phone:hidden">
        <PopoverRoot v-model:open="controlsOpen">
          <PopoverTrigger as-child>
            <button type="button" class="ix-top-bar-button" aria-label="More console controls">
              <Ellipsis :size="18" :stroke-width="1.75" aria-hidden="true" />
            </button>
          </PopoverTrigger>
          <PopoverContent align="end" :side-offset="6" class="ix-controls-popover" aria-label="Console display controls">
            <p class="ix-controls-label">Display</p>
            <div class="space-y-2">
              <ContentModeControl />
              <LiveTailControl />
              <ThemeToggle />
            </div>
            <div class="ix-controls-rule">
              <p class="ix-controls-label">Range</p>
              <IxTimeRange v-model="range" />
            </div>
          </PopoverContent>
        </PopoverRoot>
      </div>
    </div>
    <CommandMenu ref="commandMenu" />
  </header>
</template>

<style scoped>
.ix-top-bar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  min-height: var(--ix-top-bar-height);
  flex: none;
  align-items: center;
  gap: 0.625rem;
  border-bottom: 1px solid var(--ix-line);
  padding: 0.5rem var(--ix-top-bar-gutter);
  background: var(--ix-canvas);
  font-size: 0.8125rem;
}

.ix-top-bar-actions {
  display: flex;
  flex: none;
  min-width: 0;
  align-items: center;
  gap: 0.5rem;
  margin-left: auto;
}

.ix-top-bar-button {
  display: inline-flex;
  width: var(--ix-control-height);
  height: var(--ix-control-height);
  flex: none;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  color: var(--ix-fg-3);
  transition:
    color 120ms ease,
    background-color 120ms ease;
}

.ix-top-bar-button:hover {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}

.ix-crumbs {
  min-width: 6rem;
  flex: 1 1 auto;
}

.ix-crumbs-list {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 0.375rem;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 0.8125rem;
}

.ix-crumb-group {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ix-fg-2);
}

.ix-crumb-sep {
  display: flex;
  flex: none;
  color: var(--ix-fg-2);
}

.ix-crumb-page {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  color: var(--ix-fg-2);
}

.ix-crumb-object {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: var(--ix-fg-2);
}

/* A published display name is a name, not an identifier. */
.ix-crumb-object-name {
  font-family: inherit;
  font-size: inherit;
  color: var(--ix-fg-2);
}

.ix-command-field {
  display: flex;
  width: 21.25rem;
  height: var(--ix-control-height);
  align-items: center;
  gap: 0.5rem;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  padding: 0 0.625rem;
  background: var(--ix-surface);
  font-size: 0.84375rem;
  color: var(--ix-fg-3);
  transition:
    border-color 120ms ease,
    color 120ms ease;
}

.ix-command-field:hover {
  border-color: var(--ix-line-strong);
  color: var(--ix-fg-2);
}

.ix-kbd {
  display: inline-flex;
  height: 1.125rem;
  margin-left: auto;
  align-items: center;
  gap: 0.125rem;
  border: 1px solid var(--ix-line);
  border-radius: 4px;
  padding: 0 0.3125rem;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}

.ix-org-chip {
  display: flex;
  height: var(--ix-control-height);
  align-items: center;
  gap: 0.5rem;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  padding: 0 0.5rem 0 0.3125rem;
  transition:
    border-color 120ms ease,
    background-color 120ms ease;
}

.ix-org-chip:hover {
  border-color: var(--ix-line-strong);
  background: var(--ix-raised);
}

.ix-org-avatar {
  display: inline-flex;
  width: 1.5rem;
  height: 1.5rem;
  flex: none;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--ix-line-strong);
  border-radius: 5px;
  background: var(--ix-raised);
  font-size: 0.75rem;
  font-weight: 600;
  color: var(--ix-fg-1);
}
</style>
