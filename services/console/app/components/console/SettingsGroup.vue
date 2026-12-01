<script setup lang="ts">
defineProps<{
  id: string
  title: string
}>()
</script>

<template>
  <section :id="id" class="console-panel min-w-0 scroll-mt-20">
    <header class="console-panel-header">
      <h2 class="min-w-0 truncate text-sm leading-5 font-semibold tracking-[-0.01em] text-fg-1">{{ title }}</h2>
    </header>
    <slot />
  </section>
</template>
