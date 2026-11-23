<script setup lang="ts">
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"

/**
 * Console layout: sidebar 248, top bar 52, footer 36, page gutter 28 (spec §4).
 *
 * The page body is a column — header, optional verdict/KPI row, query bar, content —
 * and it ends at the content rather than stretching an empty panel. `PreviewBanner`
 * stays directly under the top bar so a preview surface is announced before its
 * first value, not after it.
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
    :style="{ '--sidebar-width': 'var(--ix-sidebar-width)' }"
  >
    <a
      href="#console-main"
      class="sr-only z-50 rounded-md border border-line bg-surface px-3 py-2 text-sm text-fg-1 focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
    >
      Skip to content
    </a>
    <AppSidebar />
    <SidebarInset class="h-svh min-w-0 overflow-hidden bg-canvas">
      <ConsoleHeader />
      <PreviewBanner />
      <main id="console-main" class="ix-page ix-scroll flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto">
        <slot />
      </main>
      <footer class="ix-footer">
        <span class="ix-footer-status">
          IBEX Harness · {{ config.public.ibexEnv }} · Read-only console
        </span>
        <nav class="ix-footer-links" aria-label="Footer">
          <a href="https://ibexharness.com/docs" target="_blank" rel="noreferrer">Documentation</a>
          <a href="https://ibexharness.com/docs/architecture/status-and-evidence" target="_blank" rel="noreferrer">
            Status &amp; evidence
          </a>
        </nav>
      </footer>
    </SidebarInset>
  </SidebarProvider>
</template>

<style scoped>
.ix-page {
  padding: 1.375rem var(--ix-page-gutter) 1rem;
  gap: 1rem;
}

.ix-footer {
  display: flex;
  height: var(--ix-footer-height);
  flex: none;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding: 0 var(--ix-page-gutter);
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  letter-spacing: 0.06em;
  color: var(--ix-fg-3);
  text-transform: uppercase;
}

.ix-footer-status,
.ix-footer-links {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ix-footer-links {
  display: flex;
  align-items: center;
  gap: 1rem;
  text-transform: none;
  letter-spacing: 0;
}

.ix-footer-links a:hover {
  color: var(--ix-fg-1);
  text-decoration: underline;
  text-underline-offset: 3px;
}
</style>
