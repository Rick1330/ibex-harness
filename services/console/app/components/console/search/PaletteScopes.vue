<script setup lang="ts">
import { nextTick, ref } from "vue"
import { PALETTE_SCOPE_FILTERS, paletteScope, type PaletteScopeFilter } from "@/lib/search-model"

/**
 * The scope chips (board 06): `All`, then the board's scope names in order.
 *
 * A single-selection filter, so it is a radio group rather than a row of
 * toggle buttons — a toggle button named "Memories" would be a second control
 * with the same accessible name as the Memories page row, and the page row has
 * to stay a button. A dashed chip means the scope has no served text query; the
 * group it opens names the contract, so the dashed border is never the only
 * signal.
 */
const props = defineProps<{ filter: PaletteScopeFilter }>()
const emit = defineEmits<{ select: [scope: PaletteScopeFilter] }>()

const chips = ref<HTMLButtonElement[]>([])

function describe(id: PaletteScopeFilter): string {
  if (id === "all") return "Search every scope"
  const scope = paletteScope(id)
  return scope.availability === "live"
    ? `${scope.chip} · live · ${scope.source}`
    : `${scope.chip} · no text query · ${scope.source}`
}

const unavailable = (id: PaletteScopeFilter): boolean =>
  id !== "all" && paletteScope(id).availability === "unavailable"

function activate(index: number): void {
  const target = PALETTE_SCOPE_FILTERS[index]
  if (!target) return
  emit("select", target.id)
  void nextTick(() => chips.value[index]?.focus())
}

function onKeydown(event: KeyboardEvent, index: number): void {
  const last = PALETTE_SCOPE_FILTERS.length - 1
  if (event.key === "ArrowRight" || event.key === "ArrowDown") {
    event.preventDefault()
    activate(index === last ? 0 : index + 1)
  } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
    event.preventDefault()
    activate(index === 0 ? last : index - 1)
  } else if (event.key === "Home") {
    event.preventDefault()
    activate(0)
  } else if (event.key === "End") {
    event.preventDefault()
    activate(last)
  }
}
</script>

<template>
  <div class="ix-palette-scopes" role="radiogroup" aria-label="Search scope">
    <button
      v-for="(chip, index) in PALETTE_SCOPE_FILTERS"
      :key="chip.id"
      :ref="(element) => (chips[index] = element as HTMLButtonElement)"
      type="button"
      role="radio"
      class="ix-palette-scope"
      :aria-checked="props.filter === chip.id"
      :data-unavailable="unavailable(chip.id) ? 'true' : undefined"
      :tabindex="props.filter === chip.id ? 0 : -1"
      :title="describe(chip.id)"
      @click="emit('select', chip.id)"
      @keydown="onKeydown($event, index)"
    >
      {{ chip.chip }}
    </button>
  </div>
</template>

<style scoped>
.ix-palette-scopes {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  padding: 0.625rem 0.875rem;
}

.ix-palette-scope {
  display: inline-flex;
  height: 1.5rem;
  align-items: center;
  border: 1px solid var(--ix-line);
  border-radius: 6px;
  padding: 0 0.5625rem;
  background: var(--ix-raised);
  font-size: 0.78125rem;
  line-height: 1;
  color: var(--ix-fg-2);
  white-space: nowrap;
  transition: border-color 120ms ease, background-color 120ms ease, color 120ms ease;
}

.ix-palette-scope:hover {
  border-color: var(--ix-line-strong);
  color: var(--ix-fg-1);
}

.ix-palette-scope[data-unavailable="true"] {
  border-style: dashed;
  border-color: var(--ix-line-strong);
  background: transparent;
  color: var(--ix-fg-3);
}

.ix-palette-scope[aria-checked="true"] {
  border-color: var(--ix-accent);
  background: var(--ix-accent-tint);
  color: var(--ix-fg-1);
}

.ix-palette-scope[aria-checked="true"][data-unavailable="true"] {
  border-style: dashed;
  border-color: var(--ix-accent);
}

@media (prefers-reduced-motion: reduce) {
  .ix-palette-scope {
    transition: none;
  }
}
</style>
