<script setup lang="ts">
import { useBreakpoint } from "@/composables/useBreakpoint"
import ConsoleNav from "@/components/console/shell/ConsoleNav.vue"

/**
 * Sidebar chrome — board 94, three drawings from one breakpoint source.
 *
 * | width        | drawing                                                      |
 * |--------------|--------------------------------------------------------------|
 * | ≥ 1536       | 200px column, labels, collapsible groups (the canvas)         |
 * | 1280 – 1535  | 64px icon rail; the label stays the accessible name           |
 * | < 1280       | overlay: off-canvas sheet with a scrim and a close control    |
 *
 * The overlay is a real dialog (`Sheet` → reka-ui), so focus is trapped while it
 * is open and restored to the trigger on close, and Escape closes it. It is
 * opened from the top bar's navigation control, which is the only entry point
 * once the column is gone — every page therefore stays reachable at every
 * width.
 *
 * The open state is `useState` so the top bar and this component share one
 * value; it is deliberately *not* persisted, because a drawer that reopened
 * itself on the next page load would cover the content the reader asked for.
 */
const { belowCompact, isRail } = useBreakpoint()
const navOpen = useState("console-nav-open", () => false)
</script>

<template>
  <aside
    v-if="!belowCompact"
    data-slot="sidebar"
    data-nav-mode="static"
    :data-mode="isRail ? 'rail' : 'full'"
    class="ix-sidebar console-sidebar"
    aria-label="Console navigation"
  >
    <ConsoleNav />
  </aside>

  <Sheet v-else :open="navOpen" @update:open="navOpen = $event">
    <SheetContent side="left" class="ix-sidebar-sheet" :show-close-button="true">
      <SheetHeader class="sr-only">
        <SheetTitle>Console navigation</SheetTitle>
        <SheetDescription>Every console surface, grouped as on the desktop sidebar.</SheetDescription>
      </SheetHeader>
      <div class="ix-sidebar console-sidebar" data-mode="full" data-nav-mode="overlay">
        <ConsoleNav />
      </div>
    </SheetContent>
  </Sheet>
</template>

<style scoped>
.ix-sidebar {
  display: flex;
  width: var(--ix-sidebar-width);
  height: 100%;
  min-height: 0;
  align-self: stretch;
  flex: none;
  flex-direction: column;
  border-right: 1px solid var(--ix-line);
  padding: 0.75rem 0.625rem;
  background: var(--ix-nav);
}

.ix-sidebar[data-mode="rail"] {
  width: var(--ix-sidebar-rail-width);
}

.ix-sidebar-sheet {
  width: var(--ix-sidebar-sheet-width);
  max-width: 88vw;
  padding: 0;
  background: var(--ix-nav);
  color: var(--ix-fg-1);
}

.ix-sidebar-sheet .ix-sidebar {
  width: 100%;
  height: 100%;
  border-right: 0;
}
</style>
