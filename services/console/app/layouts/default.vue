<script setup lang="ts">
import { SidebarProvider } from "@/components/ui/sidebar"

/**
 * Console layout: sidebar 200, top bar 56, page gutter 20 (site Console demo).
 *
 * The page body is a column — header, optional verdict/KPI row, query bar, content —
 * and it ends at the content rather than stretching an empty panel. `PreviewBanner`
 * stays directly under the top bar so a preview surface is announced before its
 * first value, not after it. The demo has no footer, so neither does the shell.
 *
 * Board 94 (Responsive layouts) changes the *shell*, not the page: the sidebar is
 * a column at 1536, an icon rail at 1280 and an overlay below that; and the page
 * gutter narrows in two steps. All of these come from the named breakpoints in
 * `main.css`, so this file carries no pixel width of its own.
 *
 * `SidebarProvider` is kept as the hydration marker the frozen e2e suite waits
 * for (`[data-console-hydrated="true"]`) and as the tooltip provider the rail's
 * labels need. It no longer owns the sidebar geometry: `AppSidebar` renders the
 * column, the rail, or the overlay itself.
 *
 * `useCompactDisplay` hydrates the browser-local density preference before the
 * hydration marker flips, so the `compact` class is on `<html>` on every page
 * and survives reload without a server read.
 */
const hydrated = ref(false)
const { hydrateCompactDisplay } = useCompactDisplay()

onMounted(() => {
  hydrateCompactDisplay()
  hydrated.value = true
})
</script>

<template>
  <SidebarProvider
    :data-console-hydrated="hydrated ? 'true' : undefined"
    class="h-svh overflow-hidden"
    :style="{ '--sidebar-width': 'var(--ix-sidebar-width)' }"
  >
    <a
      href="#console-main"
      class="sr-only z-50 rounded-md border border-line bg-surface px-3 py-2 text-sm text-fg-1 focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
    >
      Skip to content
    </a>
    <AppSidebar />
    <div class="relative flex h-svh min-w-0 flex-1 flex-col overflow-hidden bg-canvas">
      <ConsoleHeader />
      <PreviewBanner />
      <main id="console-main" class="ix-page ix-scroll flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto">
        <slot />
      </main>
    </div>
  </SidebarProvider>
</template>

<style scoped>
.ix-page {
  padding: 0.875rem var(--ix-page-gutter);
  gap: 1rem;
}
</style>
