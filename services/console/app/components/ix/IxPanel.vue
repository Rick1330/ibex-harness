<script setup lang="ts">
/**
 * `IxPanel`: the surface container (board 02 `.panel`).
 *
 * 44px header with title, optional subtitle and a right-hand slot; 10px radius;
 * 1px `line` border. `flush` drops the body padding for tables and charts that
 * own their own edges.
 */
withDefaults(
  defineProps<{
    title?: string
  /**
   * Qualifier appended to the heading's accessible name only, never painted.
   * A list panel repeats the page's own noun ("Sessions"), so without this the
   * page would expose two headings with the same name and an exact-name lookup
   * cannot tell the page title from the table's.
   */
  titleSrSuffix?: string
    sub?: string
    /** Heading level for the panel title. Panels nest under the page `h1`. */
    headingLevel?: 2 | 3 | 4
    flush?: boolean
  }>(),
  { title: undefined, titleSrSuffix: undefined, sub: undefined, headingLevel: 2, flush: false },
)

defineSlots<{
  default?: () => unknown
  actions?: () => unknown
  sub?: () => unknown
  icon?: () => unknown
}>()
</script>

<template>
  <section class="ix-panel">
    <div v-if="title || $slots.actions" class="ix-panel-header">
      <div class="flex min-w-0 items-center gap-2.5">
        <slot name="icon" />
        <component :is="`h${headingLevel}`" v-if="title" class="ix-panel-title truncate">{{ title }}<span v-if="titleSrSuffix" class="sr-only"> {{ titleSrSuffix }}</span></component>
        <span v-if="sub" class="ix-panel-sub truncate">
          <slot name="sub">{{ sub }}</slot>
        </span>
      </div>
      <div v-if="$slots.actions" class="flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
        <slot name="actions" />
      </div>
    </div>
    <div class="ix-panel-body" :data-flush="flush ? 'true' : undefined">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.ix-panel {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  border: 1px solid var(--ix-line);
  border-radius: 9px;
  background: var(--ix-surface);
}

.ix-panel-header {
  display: flex;
  /*
   * Board 94: at 390 the panel title and its actions do not fit on one line.
   * The header wraps and grows instead of pushing the panel — and the page —
   * wider than the viewport. From the tablet threshold up it still fits, so
   * `min-height` keeps the 44px canvas height without forcing it.
   */
  min-height: var(--ix-panel-header-height);
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.25rem 0.75rem;
  border-bottom: 1px solid var(--ix-line);
  padding: 0.375rem 1rem;
}

.ix-panel-sub {
  font-size: 0.78125rem;
  line-height: 1rem;
  font-weight: 400;
  color: var(--ix-fg-3);
}

.ix-panel-body {
  min-height: 0;
  flex: 1;
  padding: 0.875rem 1rem;
}

.ix-panel-body[data-flush="true"] {
  padding: 0;
}
</style>
