<script setup lang="ts">
import { SidebarProvider } from "@/components/ui/sidebar"

/**
 * Console layout: sidebar 248, top bar 52, footer 36, page gutter 28 (spec §4).
 *
 * The page body is a column — header, optional verdict/KPI row, query bar, content —
 * and it ends at the content rather than stretching an empty panel. `PreviewBanner`
 * stays directly under the top bar so a preview surface is announced before its
 * first value, not after it.
 *
 * Board 94 (Responsive layouts) changes the *shell*, not the page: the sidebar is
 * a column at 1536, an icon rail at 1280 and an overlay below that; the footer
 * wraps instead of clipping its links; and the page gutter narrows in two steps.
 * All three come from the named breakpoints in `main.css`, so this file carries no
 * pixel width of its own.
 *
 * `SidebarProvider` is kept as the hydration marker the frozen e2e suite waits
 * for (`[data-console-hydrated="true"]`) and as the tooltip provider the rail's
 * labels need. It no longer owns the sidebar geometry: `AppSidebar` renders the
 * column, the rail, or the overlay itself.
 */
const config = useRuntimeConfig()
const hydrated = ref(false)

onMounted(() => {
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
      <footer class="ix-footer">
        <span class="ix-footer-status">
          IBEX Harness · {{ config.public.ibexEnv }} · Agent lifecycle actions only · provisional
        </span>
        <nav class="ix-footer-links" aria-label="Footer">
          <a href="https://ibexharness.com/docs" target="_blank" rel="noreferrer">Documentation</a>
          <a href="https://ibexharness.com/docs/architecture/status-and-evidence" target="_blank" rel="noreferrer">
            Status &amp; evidence
          </a>
        </nav>
      </footer>
    </div>
  </SidebarProvider>
</template>

<style scoped>
.ix-page {
  padding: 1.375rem var(--ix-page-gutter) 1rem;
  gap: 1rem;
}

/*
 * Board 94 "390": the footer wraps instead of clipping. The status line and the
 * links are two rows on a phone and one row from the tablet threshold up; the
 * links wrap between themselves at any width rather than being cut with an
 * ellipsis, because a link the reader cannot see is a link the reader cannot use.
 */
.ix-footer {
  display: flex;
  min-height: var(--ix-footer-height);
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.25rem 1rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding: 0.375rem var(--ix-page-gutter);
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  letter-spacing: 0.06em;
  color: var(--ix-fg-3);
  text-transform: uppercase;
}

.ix-footer-status {
  min-width: 0;
  overflow-wrap: anywhere;
}

.ix-footer-links {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.25rem 1rem;
  text-transform: none;
  letter-spacing: 0;
}

.ix-footer-links a {
  white-space: nowrap;
}

.ix-footer-links a:hover {
  color: var(--ix-fg-1);
  text-decoration: underline;
  text-underline-offset: 3px;
}
</style>
