<script setup lang="ts">
import SessionNotExposedChip from "./SessionNotExposedChip.vue"

/**
 * The Evidence facet (board 14).
 *
 * The list projection `operator.sessions.read.v1` has no evidence field: capture
 * completeness lives on the per-turn record the session *detail* read returns, so
 * a page-level facet could only be computed by reading every session. Rather than
 * print four zeroes, the facet names what is missing and which contract it needs.
 */
</script>

<template>
  <section class="flex flex-col gap-2" aria-labelledby="session-evidence-facet">
    <div class="flex items-center justify-between gap-2">
      <h3 id="session-evidence-facet" class="text-xs font-medium text-fg-3">Evidence</h3>
      <span class="font-mono text-[0.6875rem] text-fg-3">operator.sessions.read.v1</span>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <SessionNotExposedChip
        label="evidence completeness"
        reason="per-turn field, not on the list record"
        source="operator.sessions.read.v1"
      />
    </div>
    <p class="text-[0.6875rem] leading-4 text-fg-3">
      Per turn on the session record, so not countable across a page.
    </p>
  </section>
</template>
