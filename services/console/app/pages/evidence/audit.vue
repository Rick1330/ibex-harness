<script setup lang="ts">
/**
 * `/evidence/audit` — the Evidence family's Audit log link (board 37's crumb is
 * "Lifecycle › Evidence › Audit log").
 *
 * The log itself is a single page at `/audit`, which is where the surface
 * registry and the preview banner live: `surfaceForPath("/evidence/audit")`
 * resolves the *live* evidence surface, so serving the fixture-backed log here
 * would announce a live surface while rendering preview rows. The route therefore
 * redirects to the canonical page instead of duplicating it.
 */
definePageMeta({ redirect: "/audit" })
</script>

<template>
  <div />
</template>
