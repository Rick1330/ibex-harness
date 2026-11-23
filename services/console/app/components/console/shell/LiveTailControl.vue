<script setup lang="ts">
import { useConsoleChrome } from "@/composables/useConsoleChrome"

/**
 * Top-bar live-tail control (design spec §4).
 *
 * The control is real state, not decoration: `off | live | paused`, cycled by one
 * button whose accessible name states the current state and what the next press
 * does. A page turns the control on by registering its stream; until a page does,
 * nothing streams and the dot stays neutral — the shell never shows a pulse for a
 * connection that does not exist.
 */
const { liveTailView: view, liveTail, liveTailSupported, cycleLiveTail } = useConsoleChrome()

function activate(): void {
  cycleLiveTail()
}
</script>

<template>
  <button
    type="button"
    class="ix-live-tail"
    :data-tone="view.tone"
    :data-supported="liveTailSupported ? 'true' : 'false'"
    :aria-label="view.ariaLabel"
    :aria-pressed="liveTail === 'live'"
    :title="view.ariaLabel"
    @click="activate"
  >
    <IxDot :tone="view.tone" :pulse="view.pulse" />
    <span>{{ view.label }}</span>
  </button>
</template>

<style scoped>
.ix-live-tail {
  display: inline-flex;
  height: var(--ix-control-height);
  align-items: center;
  gap: 0.4375rem;
  border: 1px solid var(--ix-line);
  border-radius: 8px;
  padding: 0 0.6875rem;
  font-size: 0.84375rem;
  color: var(--ix-fg-2);
  white-space: nowrap;
  transition: border-color 120ms ease, color 120ms ease;
}

.ix-live-tail:hover {
  border-color: var(--ix-line-strong);
  color: var(--ix-fg-1);
}

.ix-live-tail[data-supported="false"] {
  border-style: dashed;
  color: var(--ix-fg-3);
}

.ix-live-tail[data-tone="ok"] {
  border-color: color-mix(in srgb, var(--ix-ok) 45%, var(--ix-line));
  color: var(--ix-fg-1);
}

.ix-live-tail[data-tone="warn"] {
  border-color: color-mix(in srgb, var(--ix-warn) 45%, var(--ix-line));
  color: var(--ix-fg-1);
}
</style>
