<script setup lang="ts">
/**
 * `IxQueryToken`: one parsed filter rendered inside the query bar (board 02
 * `.qb .tok`, spec §7). The field and value are separate spans so the value can
 * truncate independently; free text and phrases have no field, so only the value
 * renders. `negated` prepends a minus and the button name spells the filter out.
 */
const props = withDefaults(
  defineProps<{
    /** Empty for free text and phrases. */
    field?: string
    value: string
    negated?: boolean
    /** Renders a remove control; the parent decides what removal means. */
    removable?: boolean
  }>(),
  { field: "", negated: false, removable: false },
)

const emit = defineEmits<{ remove: [] }>()

function describe(): string {
  const sign = props.negated ? "not " : ""
  return props.field ? `Remove filter ${sign}${props.field}: ${props.value}` : `Remove filter ${sign}"${props.value}"`
}
</script>

<template>
  <span class="ix-token" :data-negated="negated ? 'true' : undefined">
    <span v-if="negated" class="ix-token-negate" aria-hidden="true">−</span>
    <span v-if="field" class="ix-token-field">{{ field }}</span>
    <span class="ix-token-value" :data-phrase="!field ? 'true' : undefined">{{ value }}</span>
    <button v-if="removable" type="button" class="ix-token-remove" :aria-label="describe()" @click="emit('remove')">
      <span aria-hidden="true">×</span>
    </button>
  </span>
</template>

<style scoped>
.ix-token {
  display: inline-flex;
  max-width: 22rem;
  height: 1.5rem;
  flex: none;
  align-items: stretch;
  overflow: hidden;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.78125rem;
  font-variant-numeric: tabular-nums;
}

.ix-token-negate {
  display: flex;
  align-items: center;
  padding: 0 0.375rem 0 0.4375rem;
  color: var(--ix-crit);
}

.ix-token-field {
  display: flex;
  align-items: center;
  padding: 0 0.4375rem;
  border-right: 1px solid var(--ix-line);
  color: var(--ix-fg-3);
}

.ix-token-value {
  display: flex;
  align-items: center;
  overflow: hidden;
  padding: 0 0.5rem;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ix-fg-1);
}

.ix-token-value[data-phrase="true"] {
  color: var(--ix-fg-2);
}

.ix-token-remove {
  display: flex;
  align-items: center;
  padding: 0 0.375rem;
  border-left: 1px solid var(--ix-line);
  color: var(--ix-fg-3);
  transition: color 120ms ease, background-color 120ms ease;
}

.ix-token-remove:hover {
  background: var(--ix-surface);
  color: var(--ix-fg-1);
}
</style>
