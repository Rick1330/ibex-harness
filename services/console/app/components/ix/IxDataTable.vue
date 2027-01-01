<script setup lang="ts">
import { computed, ref, useSlots } from "vue"
import { useBreakpoint } from "@/composables/useBreakpoint"
import {
  cardShape,
  createRowSelection,
  cssColumnWidth,
  focusedRowIndex,
  isRowControlTarget,
  minimumTableWidth,
  planGridKey,
} from "@/lib/ix-table"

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
 *
 * Board 94: below the compact threshold the same rows render as cards and the
 * table is **not** in the DOM at the same time. A card leads with the title and
 * its snippet — "recognition is the point of a list" — and turns every other
 * column into a `label: value` pair, so a card is a record, not a narrow table.
 * The grid semantics, the roving tabindex, `aria-selected`, `j`/`k`/`Enter`/`Esc`
 * and the 2px tone edge are identical in both shapes, because they are the same
 * list: only the shape changes.
 *
 * Why both shapes are an ARIA grid rather than a native element, including the
 * card shape that has no `<table>`:
 *
 * - A row is a selectable member of a composite widget: `aria-selected` gives
 *   the selection a name and the roving tabindex gives the list one tab stop.
 *   Those attributes exist on `row`/`gridcell`/`option`, not on `li`, and a
 *   `<ul>`/`<li>` list cannot carry `aria-rowcount`/`aria-rowindex` either, so
 *   "use a list instead" would drop announced state rather than add any.
 * - The card shape cannot be a `<table>`: making `tr`/`td` into a stacked card
 *   needs `display: flex`/`block` on table elements, which removes the table
 *   semantics from the accessibility tree, so the "native" element would be an
 *   empty gesture with worse semantics than the grid it replaced.
 * - The grid is a read-only list of records, not a spreadsheet: it has a single
 *   tab stop (`tabindex` 0 on the active row), `j`/`k` and the arrow keys move
 *   that tab stop, `Enter` opens and `Esc` clears. That is the WAI-ARIA grid
 *   pattern applied to records, and axe reports no violation for it.
 *
 * Pointer handlers on a row or card (`click` selects, `dblclick` opens) have
 * their keyboard equivalent on the container that owns the same state: the
 * `keydown` handler below maps `j`/`k`/`ArrowDown`/`ArrowUp` to
 * `focusRow` → `select` and `Enter` to `open`, so no action is pointer-only.
 *
 * Two rules keep that handler from stealing a control's keys:
 *
 * - A key event whose target is a link, button or other control inside the row
 *   is left alone. The row is the container, so the event bubbles here, but the
 *   control owns `Enter` and `Space` — otherwise tabbing to a later row's button
 *   and pressing `Enter` opens whichever row was active instead.
 * - The selected row is the caller's `selected-key` when it supplies one, and
 *   this table's own selection when it does not. A table that enables selection
 *   without binding a key still has to remember the row the keyboard moved to,
 *   or `Enter` re-opens the first row forever.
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
    /**
     * The selected row's key. When omitted the table owns the selection (it still
     * moves its roving tabindex and opens the row `Enter` is on); passing `null`
     * is a caller that controls the selection and has none.
     */
    selectedKey?: string | null
    rowTone?: (row: never) => IxRowTone | undefined
    density?: "default" | "tall"
    maxHeight?: string
    emptyLabel?: string
    /**
     * Column whose value leads a card. Defaults to the first column: the design
     * puts the title first at every width.
     */
    titleKey?: string
    /** Wrap j/k at the ends instead of clamping (the trace triage behaviour). */
    wrapNavigation?: boolean
    /**
     * Let j/k at a clamped end bubble to a page-level handler instead of
     * preventing the default. Used when more than one grid renders one list.
     */
    yieldAtEnds?: boolean
    /** Minimum table width so fixed columns never collapse the flexible column. */
    minWidth?: string
    /**
     * Rows are a decorative loading skeleton: render them visually but keep
     * them out of the accessibility tree and out of `aria-rowcount`.
     */
    decorativeRows?: boolean
  }>(),
  {
    selectable: false,
    rowTone: undefined,
    density: "default",
    maxHeight: undefined,
    emptyLabel: "No rows",
    titleKey: undefined,
    wrapNavigation: false,
    yieldAtEnds: false,
    minWidth: undefined,
    decorativeRows: false,
  },
)

const emit = defineEmits<{
  "update:selectedKey": [key: string | null]
  open: [row: unknown]
  escape: []
}>()

const { listShape } = useBreakpoint()
const isCards = computed(() => listShape.value === "cards")
const slots = useSlots()

const root = ref<HTMLElement | null>(null)

const keys = computed(() => props.rows.map((row, index) => props.rowKey(row as never, index)))

const selection = createRowSelection({
  keys: () => keys.value,
  selectedKey: () => props.selectedKey,
  onSelect: (key) => emit("update:selectedKey", key),
})
const activeKey = selection.activeKey
const activeIndex = selection.activeIndex

function select(index: number): void {
  selection.select(index)
}

const titleColumn = computed<IxTableColumn<never> | undefined>(
  () => props.columns.find((column) => column.key === props.titleKey) ?? props.columns[0],
)

/**
 * The card shape, with each cell's slot resolved once: a caller that supplies
 * only slots has no `column.value`, so the card must render the slot the table
 * renders rather than falling through to a value that does not exist.
 */
const card = computed(() => cardShape(props.columns, props.titleKey, Object.keys(slots)))

function tabindexFor(index: number): number {
  if (!props.selectable) return -1
  return index === activeIndex.value ? 0 : -1
}

function columnValue(column: IxTableColumn<never>, row: unknown): string | number | null | undefined {
  return column.value?.(row as never)
}

function columnSecondary(column: IxTableColumn<never>, row: unknown): string | null | undefined {
  return column.secondary?.(row as never)
}

function titleValue(row: unknown): string | number | null | undefined {
  return titleColumn.value ? columnValue(titleColumn.value, row) : undefined
}

function titleSecondary(row: unknown): string | null | undefined {
  return titleColumn.value ? columnSecondary(titleColumn.value, row) : undefined
}

function toneFor(row: unknown): IxRowTone | undefined {
  return props.rowTone?.(row as never)
}

function isTypingTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && Boolean(target.closest("input, textarea, select, [contenteditable]"))
}

/**
 * Both shapes carry `data-key`, so the roving focus is one query and the
 * keyboard behaviour cannot drift between the table and the cards.
 */
function focusRow(index: number): void {
  const key = keys.value[index]
  if (key === undefined) return
  select(index)
  root.value?.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`)?.focus()
}

function onKeydown(event: KeyboardEvent): void {
  const plan = planGridKey({
    event,
    target: event.target,
    selectable: props.selectable,
    typingTarget: isTypingTarget(event.target),
    // Escape clears the selection (whose active index falls back to row 0) but
    // leaves DOM focus on the row the reader was on: act on the focused row.
    currentIndex: focusedRowIndex(event.target, keys.value) ?? activeIndex.value,
    count: props.rows.length,
    wrapNavigation: props.wrapNavigation,
    yieldAtEnds: props.yieldAtEnds,
  })
  if (plan.action === "none") return
  if (plan.action === "move") {
    event.preventDefault()
    focusRow(plan.index)
  } else if (plan.action === "select") {
    event.preventDefault()
    select(plan.rowIndex)
  } else if (plan.action === "open") {
    event.preventDefault()
    emit("open", props.rows[plan.rowIndex])
  } else if (plan.action === "escape") {
    event.preventDefault()
    selection.clear()
    emit("escape")
  }
}

/**
 * Clicks on a link or button inside a row belong to that control, not to row
 * selection/open. The table and card shapes share the guard so an agent link
 * navigates without also selecting its row and opening the preview.
 */
function onRowClick(index: number, event: MouseEvent): void {
  if (props.decorativeRows || !props.selectable || isRowControlTarget(event.target)) return
  select(index)
}

function onRowDoubleClick(row: unknown, event: MouseEvent): void {
  if (props.decorativeRows || !props.selectable || isRowControlTarget(event.target)) return
  emit("open", row)
}

function columnWidth(column: IxTableColumn<never>): string | undefined {
  return cssColumnWidth(column.width)
}

/** Fixed table layout whenever the caller declares column widths, so long text truncates. */
const fixedLayout = computed(() => props.columns.some((column) => columnWidth(column) !== undefined))

/** Declared columns plus a floor per undeclared column, so none is evicted. */
const tableMinWidth = computed(() =>
  minimumTableWidth(props.columns, { minWidth: props.minWidth }),
)
</script>

<template>
  <div ref="root" class="ix-list-root" @keydown="onKeydown">
    <div
      v-if="isCards"
      class="ix-card-list"
      role="grid"
      :aria-label="label"
      :aria-multiselectable="selectable ? 'false' : undefined"
      :aria-rowcount="decorativeRows ? undefined : rows.length"
      :aria-busy="decorativeRows ? 'true' : undefined"
    >
      <div
        v-for="(row, index) in rows"
        :key="keys[index]"
        role="row"
        class="ix-card"
        :data-key="keys[index]"
        :data-tone="toneFor(row)"
        :data-selected="decorativeRows ? undefined : activeKey !== null && activeKey === keys[index] ? 'true' : undefined"
        :aria-selected="decorativeRows ? undefined : selectable ? activeKey === keys[index] : undefined"
        :aria-rowindex="decorativeRows ? undefined : index + 1"
        :aria-hidden="decorativeRows ? 'true' : undefined"
        :tabindex="decorativeRows ? undefined : selectable ? tabindexFor(index) : undefined"
        @click="onRowClick(index, $event)"
        @dblclick="onRowDoubleClick(row, $event)"
      >
        <div role="gridcell" class="ix-card-title">
          <slot name="card-title" :row="row" :index="index">
            <slot
              v-if="card.title.slot"
              :name="card.title.slot"
              :row="row"
              :value="titleValue(row)"
              :index="index"
            />
            <template v-else>
              <span class="ix-card-primary">{{ titleValue(row) ?? "—" }}</span>
              <span v-if="titleSecondary(row)" class="ix-card-secondary">{{ titleSecondary(row) }}</span>
            </template>
          </slot>
        </div>
        <div v-if="card.fields.length > 0" class="ix-card-fields">
          <div v-for="entry in card.fields" :key="entry.column.key" role="gridcell" class="ix-card-field">
            <span class="ix-card-label">{{ entry.column.header }}</span>
            <span class="ix-card-value" :class="{ 'ix-mono-cell': entry.column.mono }">
              <slot
                v-if="entry.slot"
                :name="entry.slot"
                :row="row"
                :value="columnValue(entry.column, row)"
                :index="index"
              />
              <template v-else>{{ columnValue(entry.column, row) ?? "—" }}</template>
            </span>
          </div>
        </div>
      </div>
      <div v-if="rows.length === 0" role="row" class="ix-card-empty">
        <div role="gridcell">
          <slot name="empty">{{ emptyLabel }}</slot>
        </div>
      </div>
    </div>

    <section
      v-else
      class="ix-table-scroll ix-scroll"
      :style="maxHeight ? { maxHeight } : undefined"
      :aria-label="`${label}, scrollable`"
    >
      <table
        class="ix-data-table"
        :class="{ 'ix-data-table--fixed': fixedLayout }"
        role="grid"
        :aria-label="label"
        aria-multiselectable="false"
        tabindex="0"
        :data-density="density"
        :aria-busy="decorativeRows ? 'true' : undefined"
        :style="tableMinWidth ? { minWidth: tableMinWidth } : undefined"
      >
        <caption class="sr-only">
          {{ label }}
        </caption>
        <colgroup>
          <col
            v-for="column in columns"
            :key="column.key"
            :style="columnWidth(column) ? { width: columnWidth(column) } : undefined"
          >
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
            :data-selected="decorativeRows ? undefined : activeKey !== null && activeKey === keys[index] ? 'true' : undefined"
            :aria-selected="decorativeRows ? undefined : selectable ? activeKey === keys[index] : undefined"
            :aria-hidden="decorativeRows ? 'true' : undefined"
            :tabindex="decorativeRows ? undefined : selectable ? tabindexFor(index) : undefined"
            @click="onRowClick(index, $event)"
            @dblclick="onRowDoubleClick(row, $event)"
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
    </section>
  </div>
</template>

<style scoped>
.ix-list-root {
  min-width: 0;
}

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

/*
 * Declared column widths are a contract: fixed layout keeps a long cell value
 * inside its declared width (ellipsis) instead of letting auto table layout
 * widen the column and push later columns into horizontal scroll. Tables that
 * declare no widths keep content-based auto layout.
 */
.ix-data-table--fixed {
  table-layout: fixed;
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

/* `thead th` sets `text-align: left` with higher specificity than `.ix-align-right`. */
.ix-data-table thead th.ix-align-right {
  text-align: right;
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
  width: 3px;
  background: var(--ix-oxide);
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

/*
 * Card shape (board 94, below the compact threshold). Same selection language
 * as a row: a 2px tone edge on the card, `raised` when selected.
 */
.ix-card-list {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  padding: 0.5rem;
}

.ix-card {
  position: relative;
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
  border: 1px solid var(--ix-line-subtle);
  border-radius: 8px;
  padding: 0.625rem 0.75rem;
  background: var(--ix-surface);
}

.ix-card[data-selected="true"] {
  background: var(--ix-raised);
}

.ix-card[data-tone]::before,
.ix-card[data-selected="true"]::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  border-radius: 3px 0 0 3px;
  background: var(--ix-oxide);
}

.ix-card[data-tone="crit"]::before {
  background: var(--ix-crit);
}

.ix-card[data-tone="warn"]::before {
  background: var(--ix-warn);
}

.ix-card[data-tone="ok"]::before {
  background: var(--ix-ok);
}

.ix-card[role="row"] {
  cursor: pointer;
}

.ix-card:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}

.ix-card-title {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.125rem;
}

.ix-card-primary {
  overflow-wrap: anywhere;
  font-size: 0.875rem;
  font-weight: 500;
  line-height: 1.25rem;
  color: var(--ix-fg-1);
}

.ix-card-secondary {
  overflow-wrap: anywhere;
  font-size: 0.8125rem;
  line-height: 1.125rem;
  color: var(--ix-fg-3);
}

.ix-card-fields {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.125rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding-top: 0.375rem;
}

.ix-card-field {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 0.5rem;
  font-size: 0.8125rem;
  line-height: 1.25rem;
}

.ix-card-label {
  flex: none;
  min-width: 4.5rem;
  color: var(--ix-fg-3);
}

.ix-card-label::after {
  content: ":";
}

.ix-card-value {
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--ix-fg-2);
}

.ix-card-empty {
  border: 1px dashed var(--ix-line-strong);
  border-radius: 8px;
  padding: 1.5rem 0.75rem;
  color: var(--ix-fg-3);
  text-align: center;
}
</style>
