<script setup lang="ts">
defineProps<{ fields: Record<string, string> }>();
</script>
<template>
  <dl>
    <div v-for="(value, key) in fields" :key="key">
      <dt>{{ key }}</dt>
      <dd>{{ value }}</dd>
    </div>
  </dl>
</template>
