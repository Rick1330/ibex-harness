<script setup lang="ts">
import { computed } from "vue"
import { Clock } from "@lucide/vue"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

/**
 * `IxTimeRange`: the top-bar time range control (board 02 `.tr`, board 03).
 *
 * Presets only; a custom range arrives with the page-level chart brush, which
 * sets the same value. When the parent supplies `bounds` the control shows the
 * resolved window, so the label and the data window cannot disagree silently.
 */
export type IxTimeRangePreset = {
  value: string
  label: string
}

const props = withDefaults(
  defineProps<{
    modelValue: string
    presets?: IxTimeRangePreset[]
    /** Resolved bounds for the current window, shown in the menu footer. */
    bounds?: string
  }>(),
  {
    presets: () => [
      { value: "15m", label: "Last 15 min" },
      { value: "1h", label: "Last 1 h" },
      { value: "24h", label: "Last 24 h" },
      { value: "7d", label: "Last 7 d" },
      { value: "30d", label: "Last 30 d" },
    ],
    bounds: undefined,
  },
)

const emit = defineEmits<{ "update:modelValue": [value: string] }>()

const current = computed(
  () => props.presets.find((preset) => preset.value === props.modelValue)?.label ?? props.modelValue,
)
const detail = computed(() => props.bounds ?? `now − ${props.modelValue}`)
</script>

<template>
  <DropdownMenu>
    <DropdownMenuTrigger as-child>
      <button type="button" class="ix-time-range" :aria-label="`Time range: ${current}`" :title="`Time range: ${current}${bounds ? ` (${bounds})` : ''}`">
        <Clock :size="15" :stroke-width="1.75" aria-hidden="true" />
        <span>{{ current }}</span>
      </button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" class="w-60 p-1.5">
      <DropdownMenuLabel class="px-2 py-1.5 text-2xs font-medium text-fg-3">Time range</DropdownMenuLabel>
      <DropdownMenuSeparator />
      <DropdownMenuRadioGroup :model-value="modelValue" @update:model-value="emit('update:modelValue', String($event))">
        <DropdownMenuRadioItem v-for="preset in presets" :key="preset.value" :value="preset.value" class="pl-2 text-sm">
          <span class="text-fg-1">{{ preset.label }}</span>
          <span class="ml-auto font-mono text-2xs text-fg-3">{{ preset.value }}</span>
        </DropdownMenuRadioItem>
      </DropdownMenuRadioGroup>
      <DropdownMenuSeparator />
      <div class="flex items-center gap-2 px-2 py-1.5 text-2xs text-fg-3">
        <span class="font-mono uppercase tracking-[0.06em]">UTC</span>
        <span class="ml-auto truncate font-mono">{{ detail }}</span>
      </div>
    </DropdownMenuContent>
  </DropdownMenu>
</template>

<style scoped>
.ix-time-range {
  display: inline-flex;
  height: var(--ix-control-height);
  align-items: center;
  gap: 0.5rem;
  border: 1px solid var(--ix-line);
  border-radius: 8px;
  padding: 0 0.6875rem;
  background: var(--ix-surface);
  font-size: 0.84375rem;
  color: var(--ix-fg-1);
  white-space: nowrap;
  transition: border-color 120ms ease, background-color 120ms ease;
}

.ix-time-range:hover {
  border-color: var(--ix-line-strong);
  background: var(--ix-raised);
}
</style>
