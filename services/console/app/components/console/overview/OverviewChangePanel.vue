<script setup lang="ts">
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"

/**
 * "What changed" (board 11, right panel).
 *
 * The board reads a change feed — a dependency flipping state, a directive
 * version resolving, a delivery being poisoned. No contract in this console
 * carries ordered change events: the platform snapshot states the *current*
 * state, and the event stream is consumed as a connection indicator only. A list
 * inferred from two snapshots would be a diff of reads, not of changes, so the
 * panel is empty and says what it needs.
 */
</script>

<template>
  <IxPanel title="What changed" sub="newest first">
    <div class="flex min-h-[12rem] flex-col justify-center gap-3">
      <IxNotExposed
        label="Change feed"
        reason="no ordered change events are read here"
        source="operator.events.stream"
      />
      <p class="text-xs leading-5 text-fg-3">
        A change feed would carry the platform's own transitions — a dependency leaving <code class="font-mono">ok</code>,
        a directive version resolving, a delivery failing. This page reads snapshots, so it can state what is true now and
        cannot state what changed since the last visit.
      </p>
    </div>
  </IxPanel>
</template>
