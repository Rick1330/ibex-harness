<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import { Monitor, Moon, Sun } from "@lucide/vue"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

type Preference = "system" | "light" | "dark"

const colorMode = useColorMode()
const mounted = ref(false)

onMounted(() => {
  mounted.value = true
})

/**
 * v2 is dark-first: `nuxt.config.ts` sets `preference: "dark"`, so a reader who
 * never chose a theme gets dark, not the OS preference. The three-way control is
 * the way back to `system`, and the choice persists under the existing
 * `ibex-console-theme` storage key.
 */
const preference = computed<Preference>({
  get: () => {
    const value = colorMode.preference
    return value === "light" || value === "dark" ? value : "system"
  },
  set: (value) => {
    colorMode.preference = value
  },
})

const options: Array<{ value: Preference; label: string; hint: string; icon: typeof Sun }> = [
  { value: "system", label: "System", hint: "Follow the operating system", icon: Monitor },
  { value: "light", label: "Light", hint: "Light tokens", icon: Sun },
  { value: "dark", label: "Dark", hint: "Dark tokens (default)", icon: Moon },
]

const current = computed(() => options.find((option) => option.value === preference.value) ?? options[2]!)
const currentLabel = computed(() => (mounted.value ? current.value.label.toLowerCase() : "dark"))
const accessibleLabel = computed(() => `Color theme: ${currentLabel.value}. Choose system, light, or dark.`)
</script>

<template>
  <DropdownMenu>
    <DropdownMenuTrigger as-child>
      <button type="button" class="ix-theme-button" :aria-label="accessibleLabel" :title="accessibleLabel">
        <Monitor v-if="mounted && preference === 'system'" :size="17" :stroke-width="1.75" aria-hidden="true" />
        <Sun v-else-if="mounted && preference === 'light'" :size="17" :stroke-width="1.75" aria-hidden="true" />
        <Moon v-else :size="17" :stroke-width="1.75" aria-hidden="true" />
      </button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" class="w-56 p-1.5">
      <DropdownMenuLabel class="px-2 py-1.5 text-2xs font-medium text-fg-3">
        Color theme
      </DropdownMenuLabel>
      <DropdownMenuSeparator />
      <DropdownMenuRadioGroup v-model="preference">
        <DropdownMenuRadioItem
          v-for="option in options"
          :key="option.value"
          :value="option.value"
          class="gap-2 pl-2 text-sm"
        >
          <component :is="option.icon" :size="15" :stroke-width="1.75" aria-hidden="true" />
          <span class="flex min-w-0 flex-col">
            <span class="text-fg-1">{{ option.label }}</span>
            <span class="text-2xs text-fg-3">{{ option.hint }}</span>
          </span>
        </DropdownMenuRadioItem>
      </DropdownMenuRadioGroup>
    </DropdownMenuContent>
  </DropdownMenu>
</template>

<style scoped>
.ix-theme-button {
  display: inline-flex;
  width: var(--ix-control-height);
  height: var(--ix-control-height);
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  color: var(--ix-fg-3);
  transition: color 120ms ease, background-color 120ms ease;
}

.ix-theme-button:hover {
  background: var(--ix-raised);
  color: var(--ix-fg-1);
}
</style>
