<script setup lang="ts">
import { computed } from "vue"
import { X } from "@lucide/vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { useBreakpoint } from "@/composables/useBreakpoint"

/**
 * `PreviewDock`: the record preview, in whichever container board 94 asks for.
 *
 * | width   | container                                                     |
 * |---------|---------------------------------------------------------------|
 * | ≥ 1536  | the third column of the list page (the design canvas)          |
 * | < 1536  | a right-hand drawer, opened from a row and closed on Escape    |
 *
 * It exists once so sessions, memories, directives and explore cannot drift
 * apart: a page hands its preview body to this component as the default slot
 * and gets the column, the drawer, the scrim, the focus trap and the focus
 * restoration from the same implementation. The drawer is a reka-ui dialog, so
 * it is `role="dialog"` with a title, Escape closes it, and focus returns to the
 * control that opened it.
 *
 * The page keeps owning `open`; at the canvas width it is ignored because the
 * column is always present.
 */
const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    sub?: string
    /** Drawer side. A conversation inspector is a bottom sheet on a phone. */
    side?: "right" | "bottom"
  }>(),
  { sub: undefined, side: "right" },
)

const emit = defineEmits<{ "update:open": [value: boolean] }>()

const { previewShape, belowTablet } = useBreakpoint()

const isColumn = computed(() => previewShape.value === "column")
/** Board 94: "on a phone the turn inspector opens as a bottom sheet". */
const drawerSide = computed(() => (belowTablet.value ? "bottom" : props.side))
</script>

<template>
  <IxPanel v-if="isColumn" :title="title" :sub="sub" class="min-w-0" data-ix-preview="column">
    <template v-if="$slots.actions" #actions>
      <slot name="actions" />
    </template>
    <slot />
  </IxPanel>

  <Sheet v-else :open="open" @update:open="emit('update:open', $event)">
    <SheetContent :side="drawerSide" class="ix-preview-drawer" :show-close-button="false" data-ix-preview="drawer">
      <SheetHeader class="ix-preview-drawer-header">
        <div class="min-w-0">
          <SheetTitle class="ix-preview-drawer-title">{{ title }}</SheetTitle>
          <SheetDescription v-if="sub" class="ix-preview-drawer-sub">{{ sub }}</SheetDescription>
        </div>
        <button type="button" class="ix-preview-drawer-close" aria-label="Close preview" @click="emit('update:open', false)">
          <X :size="16" :stroke-width="1.75" aria-hidden="true" />
        </button>
      </SheetHeader>
      <div class="ix-preview-drawer-body ix-scroll">
        <slot />
      </div>
    </SheetContent>
  </Sheet>
</template>

<style scoped>
.ix-preview-drawer {
  gap: 0;
  padding: 0;
  background: var(--ix-surface);
}

/* A right drawer keeps the canvas's 470px inspector width where it fits. */
.ix-preview-drawer[data-side="right"] {
  width: min(30rem, 92vw);
  max-width: 92vw;
}

.ix-preview-drawer[data-side="bottom"] {
  max-height: 85svh;
}

.ix-preview-drawer-header {
  display: flex;
  flex: none;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.75rem;
  border-bottom: 1px solid var(--ix-line-subtle);
  padding: 0.75rem 1rem;
}

.ix-preview-drawer-title {
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--ix-fg-1);
}

.ix-preview-drawer-sub {
  margin-top: 0.125rem;
  font-size: 0.78125rem;
  color: var(--ix-fg-3);
}

.ix-preview-drawer-close {
  display: inline-flex;
  width: var(--ix-control-height);
  height: var(--ix-control-height);
  flex: none;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  color: var(--ix-fg-3);
}

.ix-preview-drawer-close:hover {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}

.ix-preview-drawer-body {
  min-height: 0;
  flex: 1;
  overflow: auto;
  padding: 0.875rem 1rem 1rem;
}
</style>
