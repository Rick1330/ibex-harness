<script setup lang="ts">
/**
 * `IxSteps`: a numbered procedure list (board 02, "Adding a surface").
 *
 * An ordered list, so the order is real and not a visual sequence of spans.
 */
export type IxStep = {
  title: string
  body?: string
}

defineProps<{ steps: IxStep[]; label?: string }>()
</script>

<template>
  <ol class="ix-steps" :aria-label="label">
    <li v-for="(step, index) in steps" :key="step.title" class="ix-step">
      <span class="ix-step-number" aria-hidden="true">{{ index + 1 }}</span>
      <span class="ix-step-body">
        <span class="ix-step-title">{{ step.title }}</span>
        <span v-if="step.body" class="ix-step-note">{{ step.body }}</span>
      </span>
    </li>
  </ol>
</template>

<style scoped>
.ix-steps {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
}

.ix-step {
  display: flex;
  align-items: flex-start;
  gap: 0.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.5625rem 0;
}

.ix-step:last-child {
  border-bottom: 0;
}

.ix-step-number {
  display: inline-flex;
  width: 1.375rem;
  height: 1.375rem;
  flex: none;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-2);
}

.ix-step-body {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.125rem;
}

.ix-step-title {
  font-size: 0.84375rem;
  font-weight: 500;
  color: var(--ix-fg-1);
}

.ix-step-note {
  font-size: 0.8125rem;
  line-height: 1.25rem;
  color: var(--ix-fg-3);
}
</style>
