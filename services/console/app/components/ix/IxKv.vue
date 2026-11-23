<script setup lang="ts">
import { computed } from "vue"

/**
 * `IxKv`: a label/value row list (board 02 `.kv`).
 *
 * 32px rows, label in `fg-3`, value right-aligned; the last row drops its border
 * so the list can sit at the bottom of a panel. Values are either plain text or
 * supplied by the `value` scoped slot for chips, links and source labels.
 */
export type IxKvItem = {
  label: string
  value?: string | number | null
  mono?: boolean
  tone?: "default" | "ok" | "warn" | "crit" | "muted"
}

const props = withDefaults(
  defineProps<{
    items: IxKvItem[]
    label?: string
  }>(),
  { label: undefined },
)

const rows = computed(() => props.items)
</script>

<template>
  <dl class="ix-kv" :aria-label="label">
    <div v-for="item in rows" :key="item.label" class="ix-kv-row">
      <dt class="ix-kv-label">{{ item.label }}</dt>
      <dd class="ix-kv-value" :data-mono="item.mono ? 'true' : undefined" :data-tone="item.tone ?? 'default'">
        <slot name="value" :item="item">{{ item.value ?? "—" }}</slot>
      </dd>
    </div>
  </dl>
</template>

<style scoped>
.ix-kv {
  display: flex;
  flex-direction: column;
  margin: 0;
}

.ix-kv-row {
  display: flex;
  height: var(--ix-control-height);
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  border-bottom: 1px solid var(--ix-line-subtle);
}

.ix-kv-row:last-child {
  border-bottom: 0;
}

.ix-kv-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.84375rem;
  color: var(--ix-fg-3);
}

.ix-kv-value {
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: flex-end;
  gap: 0.375rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.84375rem;
  color: var(--ix-fg-1);
}

.ix-kv-value[data-mono="true"] {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 0.8125rem;
}

.ix-kv-value[data-tone="ok"] {
  color: var(--ix-ok);
}

.ix-kv-value[data-tone="warn"] {
  color: var(--ix-warn);
}

.ix-kv-value[data-tone="crit"] {
  color: var(--ix-crit);
}

.ix-kv-value[data-tone="muted"] {
  color: var(--ix-fg-3);
}
</style>
