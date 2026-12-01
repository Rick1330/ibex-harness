<script setup lang="ts">
import { computed, ref } from "vue"
import { PopoverContent, PopoverRoot, PopoverTrigger } from "reka-ui"
import { Filter, X } from "@lucide/vue"
import IxFacetBody, { type IxFacet } from "@/components/ix/IxFacetBody.vue"
import { useBreakpoint } from "@/composables/useBreakpoint"

/**
 * `IxFacetPanel`: per-field value lists with counts (board 02 `.facet`, board 14).
 *
 * Board 94 decides the *container*, never the content:
 *
 * - ≥1536: inline, in the page's own column (the design canvas);
 * - 1280–1535: inside the `Filters` popover, because the list needs the width the
 *   facet column was taking;
 * - <1280: inside a bottom sheet with a scrim, an `Apply` and a `Clear`, because a
 *   popover anchored to a control in a narrow header is harder to reach than a
 *   sheet the thumb can dismiss.
 *
 * All three render the same `IxFacetBody`, so the fields, the counts, the
 * selection and the emitted `toggle`/`clear` are identical — only the frame
 * changes. `reka-ui` supplies the focus trap, Escape handling and focus
 * restoration for both frames, so a sheet is operable with the keyboard alone.
 */
const props = withDefaults(
  defineProps<{
    facets: IxFacet[]
    /** Result count for the "Filtered locally · N loaded" honesty note. */
    localCount?: number
    localNote?: string
    /** Panel heading. Board 12 says `Facets`; every other board says `Filters`. */
    title?: string
    /**
     * Forces a container. Left unset, the breakpoint decides; a page that owns a
     * toolbar can pin `inline` when it has already placed the panel.
     */
    placement?: "auto" | "inline"
  }>(),
  { localCount: undefined, localNote: undefined, title: "Filters", placement: "auto" },
)

const emit = defineEmits<{
  toggle: [field: string, value: string, selected: boolean]
  clear: []
}>()

const { facetPlacement } = useBreakpoint()
const open = ref(false)

const resolved = computed<"inline" | "popover" | "sheet">(() =>
  props.placement === "inline" ? "inline" : facetPlacement.value,
)

/** Active facet values, for the trigger's `Filters N` count. */
const activeCount = computed(() =>
  props.facets.reduce((total, facet) => total + facet.values.filter((value) => value.selected).length, 0),
)

const triggerLabel = computed(() =>
  activeCount.value > 0 ? `${props.title}, ${activeCount.value} active` : props.title,
)

const hasSelection = computed(() => activeCount.value > 0)

function onClear(): void {
  emit("clear")
}
</script>

<template>
  <section v-if="resolved === 'inline'" class="ix-facets" :aria-label="title">
    <header class="ix-facets-header">
      <h2 class="ix-panel-title">{{ title }}</h2>
      <button v-if="hasSelection" type="button" class="ix-facets-clear" @click="onClear">Clear</button>
      <span v-else class="ix-facets-hint">F to build</span>
    </header>

    <IxFacetBody
      :facets="facets"
      :local-count="localCount"
      :local-note="localNote"
      @toggle="(field, value, selected) => emit('toggle', field, value, selected)"
      @clear="onClear"
    >
      <slot />
    </IxFacetBody>
  </section>

  <div v-else class="ix-facets-compact">
    <PopoverRoot v-if="resolved === 'popover'" v-model:open="open">
      <PopoverTrigger as-child>
        <button type="button" class="ix-facets-trigger" :aria-label="triggerLabel" :aria-expanded="open">
          <Filter :size="14" :stroke-width="1.75" aria-hidden="true" />
          <span>{{ title }}</span>
          <span v-if="activeCount > 0" class="ix-facets-count">{{ activeCount }}</span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" :side-offset="6" class="ix-facets-popover" :aria-label="title">
        <IxFacetBody
          :facets="facets"
          :local-count="localCount"
          :local-note="localNote"
          @toggle="(field, value, selected) => emit('toggle', field, value, selected)"
          @clear="onClear"
        >
          <slot />
        </IxFacetBody>
      </PopoverContent>
    </PopoverRoot>

    <template v-else>
      <button type="button" class="ix-facets-trigger" :aria-label="triggerLabel" @click="open = true">
        <Filter :size="14" :stroke-width="1.75" aria-hidden="true" />
        <span>Filters</span>
        <span v-if="activeCount > 0" class="ix-facets-count">{{ activeCount }}</span>
      </button>

      <Sheet :open="open" @update:open="open = $event">
        <SheetContent side="bottom" class="ix-facets-sheet" :show-close-button="false">
          <SheetHeader class="ix-facets-sheet-header">
            <SheetTitle class="ix-panel-title">{{ title }}</SheetTitle>
            <button
              type="button"
              class="ix-facets-sheet-close"
              :aria-label="`Close ${title.toLowerCase()}`"
              @click="open = false"
            >
              <X :size="16" :stroke-width="1.75" aria-hidden="true" />
            </button>
          </SheetHeader>

          <IxFacetBody
            :facets="facets"
            :local-count="localCount"
            :local-note="localNote"
            @toggle="(field, value, selected) => emit('toggle', field, value, selected)"
            @clear="onClear"
          >
            <slot />
          </IxFacetBody>

          <SheetFooter class="ix-facets-sheet-footer">
            <button type="button" class="ix-facets-sheet-clear" :disabled="!hasSelection" @click="onClear">
              Clear
            </button>
            <button type="button" class="ix-facets-sheet-apply" @click="open = false">Apply</button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </template>
  </div>
</template>

<style scoped>
.ix-facets {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  border: 1px solid var(--ix-line);
  border-radius: 10px;
  background: var(--ix-surface);
}

.ix-facets-header {
  display: flex;
  min-height: var(--ix-panel-header-height);
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.25rem 0.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.375rem 1rem;
}

.ix-facets-clear {
  font-size: 0.75rem;
  color: var(--ix-fg-2);
  text-decoration: underline;
  text-decoration-color: var(--ix-line-strong);
  text-underline-offset: 3px;
}

.ix-facets-clear:hover {
  color: var(--ix-fg-1);
  text-decoration-color: var(--ix-accent);
}

.ix-facets-hint {
  font-family: var(--font-mono);
  font-size: 0.71875rem;
  color: var(--ix-fg-3);
}

/*
 * The compact frame. It sits where the inline panel sat, so the page's column
 * keeps a single readable control instead of an empty track, and it is a normal
 * 32px button so it never grows the row it lives in.
 */
.ix-facets-compact {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.5rem;
}

.ix-facets-trigger {
  display: inline-flex;
  height: var(--ix-control-height);
  align-items: center;
  gap: 0.5rem;
  align-self: flex-start;
  border: 1px solid var(--ix-line);
  border-radius: 8px;
  padding: 0 0.625rem;
  background: var(--ix-surface);
  font-size: 0.8125rem;
  color: var(--ix-fg-2);
  transition: border-color 120ms ease, color 120ms ease;
}

.ix-facets-trigger:hover {
  border-color: var(--ix-line-strong);
  color: var(--ix-fg-1);
}

.ix-facets-trigger:focus-visible {
  outline: 2px solid var(--ix-accent);
  outline-offset: 2px;
}

.ix-facets-count {
  display: inline-flex;
  min-width: 1.125rem;
  height: 1.125rem;
  align-items: center;
  justify-content: center;
  border-radius: 9999px;
  padding: 0 0.3125rem;
  background: var(--ix-accent-tint);
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  color: var(--ix-accent);
}

.ix-facets-popover {
  z-index: 50;
  display: flex;
  width: min(21rem, calc(100vw - 2rem));
  max-height: min(28rem, calc(100vh - 6rem));
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--ix-line-strong);
  border-radius: 12px;
  background: var(--ix-overlay);
  box-shadow: 0 24px 60px color-mix(in srgb, var(--ix-canvas) 55%, transparent);
}

.ix-facets-sheet {
  max-height: 82svh;
  padding: 0;
  background: var(--ix-surface);
}

.ix-facets-sheet-header {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.75rem 1rem;
}

.ix-facets-sheet-close {
  display: inline-flex;
  width: var(--ix-control-height);
  height: var(--ix-control-height);
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  color: var(--ix-fg-3);
}

.ix-facets-sheet-close:hover {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}

.ix-facets-sheet-footer {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: flex-end;
  gap: 0.5rem;
  border-top: 1px solid var(--ix-line-subtle);
  padding: 0.75rem 1rem;
}

.ix-facets-sheet-clear,
.ix-facets-sheet-apply {
  display: inline-flex;
  height: var(--ix-control-height);
  align-items: center;
  border-radius: 8px;
  padding: 0 0.875rem;
  font-size: 0.8125rem;
}

.ix-facets-sheet-clear {
  border: 1px solid var(--ix-line);
  color: var(--ix-fg-2);
}

.ix-facets-sheet-clear:disabled {
  color: var(--ix-fg-off);
}

.ix-facets-sheet-apply {
  border: 1px solid var(--ix-fg-1);
  background: var(--ix-fg-1);
  color: var(--ix-canvas);
  font-weight: 500;
}
</style>
