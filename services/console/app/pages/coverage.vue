<script setup lang="ts">
import CoverageView from "@/components/console/data-coverage/CoverageView.vue"

/**
 * Data coverage.
 *
 * The page has no URL state: the board shows one table, and a filter would only
 * hide rows from a set of seventeen. `/coverage` is the whole contract, so a
 * copied link always reproduces the full view.
 *
 * It renders on the existing `platform` surface definition (plan D5) and is not
 * a registry entry of its own; navigation for it is a shell concern.
 */
useHead({ title: "Data coverage · IBEX Console" })
</script>

<template>
  <CoverageView />
</template>
