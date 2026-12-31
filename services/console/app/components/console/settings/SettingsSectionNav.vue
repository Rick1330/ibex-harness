<script setup lang="ts">
import type { SettingsSection, SettingsSectionLink } from "@/lib/settings-detail"

/**
 * The board-40 left rail, scoped to the active category.
 *
 * It is a real navigation landmark with one `aria-current` item, so a reader can
 * move section by section without the category tabs losing their place. The
 * category tabs remain the URL's primary control (`?section=`); this rail is the
 * same state, one level down.
 */
defineProps<{ links: SettingsSectionLink[]; active: SettingsSection }>()

const emit = defineEmits<{ select: [section: SettingsSection] }>()
</script>

<template>
  <nav class="flex min-w-0 flex-col gap-0.5" aria-label="Settings sections">
    <button
      v-for="link in links"
      :key="link.id"
      type="button"
      class="flex h-[34px] items-center rounded-md px-3 text-left text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      :class="
        link.id === active
          ? 'bg-oxide-tint text-fg-1 shadow-[inset_2px_0_0_var(--ix-oxide)]'
          : 'text-fg-2 hover:bg-raised/60 hover:text-fg-1'
      "
      :data-active="link.id === active ? 'true' : undefined"
      :aria-current="link.id === active ? 'page' : undefined"
      @click="emit('select', link.id)"
    >
      {{ link.label }}
    </button>
  </nav>
</template>
