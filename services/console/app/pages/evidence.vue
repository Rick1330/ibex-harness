<script setup lang="ts">
/**
 * The Evidence route shell (plan D6/D7).
 *
 * A parent page in `pages/` becomes the parent route of every page under
 * `pages/<name>/`, so it has to render `<NuxtPage />` or Nuxt drops the children
 * (`NUXT_E4016`). This shell holds nothing: the index page is the board-34 body
 * and the two child routes are the deliveries list and an erasure receipt.
 */
</script>

<template>
  <NuxtPage />
</template>
