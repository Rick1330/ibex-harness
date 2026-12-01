<script setup lang="ts">
/**
 * `IxKpi`: one figure in an `IxKpiRow` (board 02 `.kpi`).
 *
 * Label 12.5/16 in `fg-3`, value 24/30 tabular, optional delta in mono and an
 * optional inline sparkline slot. The value is the only large type, so the row
 * scans as numbers first. The `marker` slot sits at the end of the label row, for
 * the chip that says a figure came from a proposed contract rather than a read.
 */
withDefaults(
  defineProps<{
    label: string
    value: string
    /** Unit rendered beside the value, part of the accessible text. */
    unit?: string
    /** Signed change, e.g. "+4.2%" or "+0.4 pt". */
    delta?: string
    deltaTone?: "neutral" | "ok" | "warn" | "crit"
    /** Supporting line under the value. */
    helper?: string
  }>(),
  { unit: undefined, delta: undefined, deltaTone: "neutral", helper: undefined },
)
</script>

<template>
  <div class="ix-kpi">
    <dt class="ix-kpi-label">
      {{ label }}
      <slot name="marker" />
    </dt>
    <dd class="ix-kpi-value-row">
      <span class="ix-kpi-value">
        {{ value }}<span v-if="unit" class="ix-kpi-unit">{{ unit }}</span>
      </span>
      <span class="ix-kpi-meta">
        <span v-if="delta" class="ix-kpi-delta" :data-tone="deltaTone">{{ delta }}</span>
        <slot name="spark" />
      </span>
    </dd>
    <dd v-if="helper" class="ix-kpi-helper">{{ helper }}</dd>
  </div>
</template>

<style scoped>
.ix-kpi {
  display: flex;
  min-width: 0;
  flex: 1 1 0;
  flex-direction: column;
  gap: 0.125rem;
  padding: 0.75rem 1rem;
  border-right: 1px solid var(--ix-line-subtle);
}

.ix-kpi:last-child {
  border-right: 0;
}

.ix-kpi-label {
  display: flex;
  justify-content: space-between;
  font-size: 0.78125rem;
  line-height: 1rem;
  color: var(--ix-fg-3);
}

.ix-kpi-value-row {
  display: flex;
  min-width: 0;
  align-items: flex-end;
  justify-content: space-between;
  gap: 0.5rem;
}

.ix-kpi-value {
  font-family: var(--font-sans);
  font-size: 1.5rem;
  line-height: 1.875rem;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.025em;
  color: var(--ix-fg-1);
}

.ix-kpi-unit {
  margin-left: 0.125rem;
  font-size: 0.78125rem;
  font-weight: 400;
  letter-spacing: 0;
  color: var(--ix-fg-3);
}

.ix-kpi-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}

.ix-kpi-delta {
  font-family: var(--font-mono);
  font-size: 0.75rem;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-3);
}

.ix-kpi-delta[data-tone="ok"] {
  color: var(--ix-ok);
}

.ix-kpi-delta[data-tone="warn"] {
  color: var(--ix-warn);
}

.ix-kpi-delta[data-tone="crit"] {
  color: var(--ix-crit);
}

.ix-kpi-helper {
  font-size: 0.75rem;
  line-height: 1rem;
  color: var(--ix-fg-3);
}
</style>
