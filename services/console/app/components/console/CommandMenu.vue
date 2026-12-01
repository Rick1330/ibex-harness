<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import PaletteField from "./search/PaletteField.vue"
import PaletteResults from "./search/PaletteResults.vue"
import PaletteScopes from "./search/PaletteScopes.vue"
import { unavailableScopes, type PaletteRow, type PaletteScopeFilter } from "@/lib/search-model"
import { paletteAgentKey, paletteAgentRequest, usePaletteAgentSearch, type PaletteAgentRequest } from "@/lib/search-read"
import {
  activeOptionId,
  clampIndex,
  INITIAL_PALETTE_STATE,
  reducePalette,
  resultSummary,
  type PaletteAction,
  type PaletteState,
} from "@/lib/search-reducer"
import { agentRows, pageRows, rememberRecent, suggestionValues } from "@/lib/search-rows"
import { buildPaletteSections } from "@/lib/search-sections"
import {
  applyCompletion,
  readPaletteQuery,
  removeLastClause,
  suggestionsFor,
  type PaletteSuggestion,
} from "@/lib/search-query"

/**
 * The ⌘K palette (board 06).
 *
 * The dialog is a native `<dialog>` opened with `showModal()`, so Escape, the
 * focus trap and focus restoration are the platform's, not a hand-rolled key
 * handler's. Everything with a rule lives in `app/lib/search-*`: the query
 * editor, the ranker, the section builder, the keyboard reducer and the one live
 * read. This component owns state and wiring only.
 *
 * Data: pages come from the navigation registry and agents from
 * `operator.agents.read.v1`, the one entity contract that accepts a text query.
 * Every other scope renders the contract it would need instead of rows.
 */
const RESULTS_ID = "ix-palette-results"
const DEBOUNCE_MS = 180

const dialog = ref<HTMLDialogElement | null>(null)
const field = ref<InstanceType<typeof PaletteField> | null>(null)
const state = ref<PaletteState>(INITIAL_PALETTE_STATE)
const recents = ref<PaletteRow[]>([])
/** The settled request the Agents read uses; typing does not fire a request per key. */
const agentRequest = ref<PaletteAgentRequest | null>(null)
/** A new term is waiting out the debounce: the rows on screen no longer answer it. */
const settling = ref(false)

const pages = pageRows()
const query = computed(() => readPaletteQuery(state.value.query))
const agentSearch = usePaletteAgentSearch(() => agentRequest.value)
/**
 * Rows, pending and failure all belong to a request. With no request there is
 * nothing to show: after a search is cleared or the palette closes, the entry's
 * last response must not reappear as an Agents group at rest.
 */
const agentRowsForQuery = computed(() => (agentRequest.value ? agentRows(agentSearch.page.value) : []))
const agentsPending = computed(
  () => agentRequest.value !== null && (settling.value || agentSearch.status.value === "pending"),
)
const agentsFailureMeta = computed(() =>
  agentRequest.value && agentSearch.failure.value ? agentSearch.meta.value : null,
)

const sections = computed(() =>
  buildPaletteSections({
    query: query.value,
    filter: state.value.filter,
    recents: recents.value,
    pages,
    agents: {
      rows: agentRowsForQuery.value,
      pending: agentsPending.value,
      failureMeta: agentsFailureMeta.value,
    },
  }),
)

/**
 * A shrinking result list (the Agents read resolving, a failure replacing rows)
 * must not leave the pointer past its end: the field would name one row as the
 * active descendant while Enter opened nothing.
 */
const activeIndex = computed(() => clampIndex(state.value.activeIndex, sections.value.navigable.length))

const suggestions = computed(() =>
  suggestionsFor(query.value, { values: suggestionValues([...pages, ...agentRowsForQuery.value]) }),
)

const activeDescendant = computed(() => activeOptionId(sections.value.navigable, activeIndex.value))
const summary = computed(() => resultSummary(sections.value.count))
const scopeNote = computed(() => unavailableScopes().map((scope) => scope.chip).join(" · "))

let debounce: ReturnType<typeof setTimeout> | null = null

watch(
  () => [state.value.open, state.value.query] as const,
  ([open]) => {
    if (debounce) clearTimeout(debounce)
    if (!open) {
      agentRequest.value = null
      settling.value = false
      return
    }
    const next = paletteAgentRequest(query.value)
    if (paletteAgentKey(next) === paletteAgentKey(agentRequest.value)) {
      settling.value = false
      return
    }
    if (!next) {
      agentRequest.value = null
      settling.value = false
      return
    }
    settling.value = true
    debounce = setTimeout(() => {
      agentRequest.value = next
      settling.value = false
      agentSearch.refresh()
    }, DEBOUNCE_MS)
  },
  { immediate: true },
)

watch(activeDescendant, async (id) => {
  if (!id || !import.meta.client) return
  await nextTick()
  document.getElementById(id)?.scrollIntoView({ block: "nearest" })
})

function dispatch(action: PaletteAction): void {
  state.value = reducePalette(state.value, action, sections.value.navigable.length)
}

function openMenu(): void {
  if (dialog.value?.open) return
  dispatch({ type: "open" })
  dialog.value?.showModal()
  void nextTick(() => field.value?.focus())
}

function closeMenu(): void {
  dialog.value?.close()
}

/** Fired by the dialog for Escape, the close button and `close()` alike. */
function onClose(): void {
  dispatch({ type: "close" })
  agentRequest.value = null
  settling.value = false
}

function onBackdrop(event: MouseEvent): void {
  if (event.target === dialog.value) closeMenu()
}

function setQuery(value: string): void {
  dispatch({ type: "query", value })
}

function selectScope(scope: PaletteScopeFilter): void {
  dispatch({ type: "filter", scope })
}

function complete(suggestion: PaletteSuggestion): void {
  setQuery(applyCompletion(query.value, suggestion))
  void nextTick(() => field.value?.focus())
}

function openRow(row: PaletteRow | undefined, newTab = false): void {
  if (!row) return
  recents.value = rememberRecent(recents.value, row)
  closeMenu()
  if (newTab) {
    window.open(row.to, "_blank", "noopener")
    return
  }
  void navigateTo(row.to)
}

function onFieldKeydown(event: KeyboardEvent): void {
  if (event.key === "ArrowDown") {
    event.preventDefault()
    dispatch({ type: "move", delta: 1 })
    return
  }
  if (event.key === "ArrowUp") {
    event.preventDefault()
    dispatch({ type: "move", delta: -1 })
    return
  }
  if (event.key === "Enter") {
    event.preventDefault()
    openRow(sections.value.navigable[activeIndex.value], event.metaKey || event.ctrlKey)
    return
  }
  if (event.key === "Tab") {
    const first = suggestions.value[0]
    if (!first) return
    event.preventDefault()
    complete(first)
    return
  }
  if (event.key === "Backspace" && query.value.fragment === "" && query.value.committed) {
    event.preventDefault()
    setQuery(removeLastClause(query.value.committed))
  }
}

function onGlobalKeydown(event: KeyboardEvent): void {
  if (!(event.metaKey || event.ctrlKey) || event.altKey) return
  if (event.key.toLowerCase() !== "k") return
  event.preventDefault()
  if (dialog.value?.open) closeMenu()
  else openMenu()
}

const TABBABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * Wrap Tab at the ends of the dialog.
 *
 * `showModal()` makes the page behind inert, so focus can never reach it, but
 * Chromium lets the sequential order leave the dialog (and the document) after
 * the last control and re-enter on the next Tab. Wrapping keeps
 * `document.activeElement` inside the dialog for the whole cycle, which is what
 * a keyboard trap has to mean. `defaultPrevented` keeps the field's own
 * Tab-completes-a-token behaviour in charge.
 */
function onDialogKeydown(event: KeyboardEvent): void {
  // Escape is handled here, not left to the dialog's native `cancel`: Chromium's
  // `input[type=search]` consumes Escape to clear its own value once it has text,
  // so the palette would stop closing as soon as the operator typed. The
  // keydown reaches this handler first, and `preventDefault` stops the native
  // clear so the two do not both fire.
  if (event.key === "Escape" && !event.defaultPrevented) {
    event.preventDefault()
    closeMenu()
    return
  }
  if (event.key !== "Tab" || event.defaultPrevented) return
  const root = dialog.value
  if (!root) return
  const items = [...root.querySelectorAll<HTMLElement>(TABBABLE)].filter(
    (element) => element.tabIndex >= 0 && element.getClientRects().length > 0,
  )
  const first = items[0]
  const last = items[items.length - 1]
  if (!first || !last) return
  if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  } else if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  }
}

onMounted(() => window.addEventListener("keydown", onGlobalKeydown))
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onGlobalKeydown)
  if (debounce) clearTimeout(debounce)
})

defineExpose({ open: openMenu })
</script>

<template>
  <dialog
    ref="dialog"
    class="ix-palette-dialog"
    aria-label="Search console"
    aria-modal="true"
    @close="onClose"
    @cancel.prevent="closeMenu"
    @click="onBackdrop"
    @keydown="onDialogKeydown"
  >
    <div class="ix-palette-panel">
      <PaletteField
        ref="field"
        :query="query"
        :results-id="RESULTS_ID"
        :active-descendant="activeDescendant"
        :suggestions="suggestions"
        @update:query="setQuery"
        @keydown="onFieldKeydown"
        @complete="complete"
      />

      <PaletteScopes :filter="state.filter" @select="selectScope" />

      <PaletteResults
        :sections="sections.sections"
        :navigable="sections.navigable"
        :active-index="activeIndex"
        :terms="query.terms"
        :results-id="RESULTS_ID"
        :filter="state.filter"
        @select="openRow"
        @activate="dispatch({ type: 'activate', index: $event })"
        @retry="agentSearch.refresh()"
      />

      <div class="ix-palette-footer">
        <span class="ix-palette-key"><kbd>↑↓</kbd> move</span>
        <span class="ix-palette-key"><kbd>↵</kbd> open</span>
        <span class="ix-palette-key"><kbd>⌘↵</kbd> new tab</span>
        <span class="ix-palette-key"><kbd>tab</kbd> complete</span>
        <span class="ix-palette-count">{{ summary }}</span>
      </div>

      <p class="sr-only" role="status" aria-live="polite">{{ summary }}</p>
    </div>

    <p class="ix-palette-caption">
      Results match titles and message text, then ids. Content search needs a capture policy that stores content.
      <span class="ix-palette-caption-scopes">No text query: {{ scopeNote }}.</span>
    </p>
  </dialog>
</template>

<style scoped>
.ix-palette-dialog {
  inset: 0;
  width: min(61.25rem, calc(100vw - 2rem));
  max-width: none;
  max-height: calc(100vh - 4rem);
  margin: 9vh auto auto;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  overflow: visible;
}

.ix-palette-dialog::backdrop {
  background: color-mix(in srgb, var(--ix-canvas) 93%, transparent);
}

.ix-palette-panel {
  display: flex;
  max-height: min(calc(100vh - 11rem), 48rem);
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--ix-line-strong);
  border-radius: 14px;
  background: var(--ix-overlay);
  box-shadow: 0 24px 60px color-mix(in srgb, var(--ix-canvas) 55%, transparent);
}

.ix-palette-footer {
  display: flex;
  height: 2.375rem;
  flex: none;
  align-items: center;
  gap: 1rem;
  border-top: 1px solid var(--ix-line);
  padding: 0 0.875rem;
  font-size: 0.75rem;
  color: var(--ix-fg-3);
}

.ix-palette-key {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
}

.ix-palette-key kbd,
.ix-palette-count {
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}

.ix-palette-key kbd {
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.3125rem;
  background: var(--ix-raised);
  line-height: 1.125rem;
}

.ix-palette-count {
  margin-left: auto;
  color: var(--ix-fg-3);
}

.ix-palette-caption {
  margin: 0.875rem 0 0;
  text-align: center;
  font-size: 0.8125rem;
  line-height: 1.25rem;
  color: var(--ix-fg-3);
}

.ix-palette-caption-scopes {
  display: block;
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}

@media (prefers-reduced-motion: reduce) {
  .ix-palette-panel {
    scroll-behavior: auto;
  }
}
</style>
