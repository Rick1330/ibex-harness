<script setup lang="ts">
import { computed, ref } from "vue"

/**
 * `IxDataTable`: the house list (plan D4 — hand-rolled, not TanStack).
 *
 * Density comes from the token layer: 32px sticky header, 36px rows, 54px in
 * `tall` density for two-line cells. Selection is a real ARIA grid selection:
 * when `selectable`, the table takes `role="grid"`, the active row holds the
 * roving tabindex, `aria-selected` carries the state, and `j`/`k` (plus the arrow
 * keys) move, `Enter` opens, `Esc` clears. A row tone paints the 2px left edge,
 * and the caller still renders a word or icon in the row — colour is never the
 * only signal.
 */
export type IxTableColumn<T> = {
  key: string
  header: string
  /** Plain-text cell value; ignored when the `cell-<key>` slot is used. */
  value?: (row: T) => string | number | null | undefined
  /** Supporting second line (12.5px, `fg-3`). Implies `tall` density usage. */
  secondary?: (row: T) => string | null | undefined
  width?: string
  align?: "left" | "right"
  mono?: boolean
  /** Visually hidden header, for the status dot or edge column. */
  srOnlyHeader?: boolean
}

export type IxRowTone = "ok" | "warn" | "crit"

/*
 * Column generics: Vue cannot type a generic prop per usage site, so the table
 * takes `IxTableColumn<never>[]`. `never` parameters accept a `(row: T)` accessor
 * for any `T` under `strictFunctionTypes`, which keeps callers fully typed while
 * the component stays row-agnostic.
 */
const props = withDefaults(
  defineProps<{
    columns: IxTableColumn<never>[]
    rows: unknown[]
    /** Accessible table name; rendered as a visually hidden caption. */
    label: string
    rowKey: (row: never, index: number) => string
    selectable?: boolean
    selectedKey?: string | null
    rowTone?: (row: never) => IxRowTone | undefined
    density?: "default" | "tall"
    maxHeight?: string
    emptyLabel?: string
  }>(),
  {
    selectable: false,
    selectedKey: null,
    rowTone: undefined,
    density: "default",
    maxHeight: undefined,
    emptyLabel: "No rows",
  },
)

const emit = defineEmits<{
  "update:selectedKey": [key: string | null]
  open: [row: unknown]
  escape: []
}>()

const table = ref<HTMLTableElement | null>(null)

const keys = computed(() => props.rows.map((row, index) => props.rowKey(row as never, index)))
const activeIndex = computed(() => {
  const index = props.selectedKey ? keys.value.indexOf(props.selectedKey) : -1
  return index === -1 ? (props.rows.length > 0 ? 0 : -1) : index
})

function tabindexFor(index: number): number {
  if (!props.selectable) return -1
  return index === activeIndex.value ? 0 : -1
}

function select(index: number): void {
  const key = keys.value[index]
  if (key !== undefined) emit("update:selectedKey", key)
}

function columnValue(column: IxTableColumn<never>, row: unknown): string | number | null | undefined {
  return column.value?.(row as never)
}

function columnSecondary(column: IxTableColumn<never>, row: unknown): string | null | undefined {
  return column.secondary?.(row as never)
}

function toneFor(row: unknown): IxRowTone | undefined {
  return props.rowTone?.(row as never)
}

function isTypingTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && Boolean(target.closest("input, textarea, select, [contenteditable]"))
}

function focusRow(index: number): void {
  const key = keys.value[index]
  if (key === undefined) return
  select(index)
  table.value
    ?.querySelector<HTMLElement>(`tr[data-key="${CSS.escape(key)}"]`)
    ?.focus()
}

function onKeydown(event: KeyboardEvent): void {
  if (!props.selectable || isTypingTarget(event.target)) return
  const current = activeIndex.value
  if (event.key === "j" || event.key === "ArrowDown") {
    event.preventDefault()
    focusRow(Math.min(current + 1, props.rows.length - 1))
  } else if (event.key === "k" || event.key === "ArrowUp") {
    event.preventDefault()
    focusRow(Math.max(current - 1, 0))
  } else if (event.key === "Enter") {
    const row = props.rows[current]
    if (row === undefined) return
    event.preventDefault()
    emit("open", row)
  } else if (event.key === "Escape") {
    event.preventDefault()
    emit("update:selectedKey", null)
    emit("escape")
  }
}
</script>

<template>
  <div class="ix-table-scroll ix-scroll" :style="maxHeight ? { maxHeight } : undefined">
    <table
      ref="table"
      class="ix-data-table"
      :role="selectable ? 'grid' : undefined"
      :aria-multiselectable="selectable ? 'false' : undefined"
      :data-density="density"
      @keydown="onKeydown"
    >
      <caption class="sr-only">
        {{ label }}
      </caption>
      <colgroup>
        <col v-for="column in columns" :key="column.key" :style="column.width ? { width: column.width } : undefined" >
      </colgroup>
      <thead>
        <tr>
          <th
            v-for="column in columns"
            :key="column.key"
            scope="col"
            :class="{ 'ix-align-right': column.align === 'right' }"
          >
            <span :class="column.srOnlyHeader ? 'sr-only' : undefined">{{ column.header }}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="(row, index) in rows"
          :key="keys[index]"
          :data-key="keys[index]"
          :data-tone="toneFor(row)"
          :data-selected="selectedKey === keys[index] ? 'true' : undefined"
          :aria-selected="selectable ? selectedKey === keys[index] : undefined"
          :tabindex="selectable ? tabindexFor(index) : undefined"
          @click="selectable && select(index)"
          @dblclick="selectable && emit('open', row)"
        >
          <td
            v-for="column in columns"
            :key="column.key"
            :class="[
              { 'ix-align-right': column.align === 'right', 'ix-mono-cell': column.mono },
            ]"
          >
            <slot :name="`cell-${column.key}`" :row="row" :value="columnValue(column, row)" :index="index">
              <span class="ix-cell">
                <span class="ix-cell-primary">{{ columnValue(column, row) ?? "—" }}</span>
                <span v-if="columnSecondary(column, row)" class="ix-cell-secondary">{{ columnSecondary(column, row) }}</span>
              </span>
            </slot>
          </td>
        </tr>
        <tr v-if="rows.length === 0">
          <td :colspan="columns.length" class="ix-empty-cell">
            <slot name="empty">{{ emptyLabel }}</slot>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.ix-table-scroll {
  min-width: 0;
  overflow: auto;
}

.ix-data-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.84375rem;
}

.ix-data-table thead th {
  position: sticky;
  top: 0;
  z-index: 1;
  height: var(--ix-table-header-height);
  border-bottom: 1px solid var(--ix-line);
  padding: 0 0.875rem;
  background: var(--ix-surface);
  text-align: left;
  font-size: 0.75rem;
  font-weight: 500;
  color: var(--ix-fg-3);
  white-space: nowrap;
}

.ix-data-table thead th:first-child {
  padding-left: 1rem;
}

.ix-data-table tbody td {
  position: relative;
  height: var(--ix-table-row-height);
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.25rem 0.875rem;
  color: var(--ix-fg-2);
  vertical-align: middle;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ix-data-table tbody td:first-child {
  padding-left: 1rem;
}

.ix-data-table[data-density="tall"] tbody td {
  height: 3.375rem;
}

.ix-data-table tbody tr:last-child td {
  border-bottom: 0;
}

.ix-data-table tbody tr[data-tone] td:first-child::before,
.ix-data-table tbody tr[data-selected="true"] td:first-child::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 2px;
  background: var(--ix-fg-1);
}

.ix-data-table tbody tr[data-tone="crit"] td:first-child::before {
  background: var(--ix-crit);
}

.ix-data-table tbody tr[data-tone="warn"] td:first-child::before {
  background: var(--ix-warn);
}

.ix-data-table tbody tr[data-tone="ok"] td:first-child::before {
  background: var(--ix-ok);
}

.ix-data-table tbody tr[data-selected="true"] {
  background: var(--ix-raised);
}

.ix-data-table[role="grid"] tbody tr {
  cursor: pointer;
}

.ix-data-table tbody tr:hover {
  background: color-mix(in srgb, var(--ix-fg-1) 3%, transparent);
}

.ix-data-table tbody tr:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: -2px;
}

.ix-align-right {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.ix-mono-cell {
  font-family: var(--font-mono);
  font-size: 0.8125rem;
  font-variant-numeric: tabular-nums;
  color: var(--ix-fg-2);
}

.ix-cell {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 1px;
}

.ix-cell-primary {
  overflow: hidden;
  text-overflow: ellipsis;
}

.ix-cell-secondary {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 0.78125rem;
  line-height: 1rem;
  color: var(--ix-fg-3);
}

.ix-empty-cell {
  height: 6rem;
  color: var(--ix-fg-3);
  text-align: center;
  white-space: normal;
}
</style>
