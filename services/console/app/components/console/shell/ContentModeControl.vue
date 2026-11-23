<script setup lang="ts">
import { ChevronDown, Eye } from "@lucide/vue"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useCapturePolicy } from "@/composables/useCapturePolicy"

/**
 * Top-bar capture-policy chip (design spec §4 and §6).
 *
 * The chip shows the *effective* mode, not the board's constant: the org default is
 * `metadata_only`, and an agent can be overridden to `full_content`. The top bar has
 * no agent context, so it shows the org default and lists the overrides in its menu.
 */
const { state, label, overrides } = useCapturePolicy()
</script>

<template>
  <DropdownMenu>
    <DropdownMenuTrigger as-child>
      <button
        type="button"
        class="ix-topbar-control"
        title="Capture policy decides what exists to show"
        :aria-label="`${label}. Capture policy details.`"
      >
        <Eye :size="15" :stroke-width="1.75" aria-hidden="true" />
        <span>{{ label }}</span>
        <ChevronDown class="ix-topbar-chevron" :size="13" :stroke-width="1.75" aria-hidden="true" />
      </button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" class="w-80 p-1.5">
      <DropdownMenuLabel class="px-2 py-1.5 text-2xs font-medium text-fg-3">Capture policy</DropdownMenuLabel>
      <DropdownMenuSeparator />
      <dl class="flex flex-col gap-1 px-2 py-1.5 text-xs">
        <div class="flex items-center justify-between gap-3">
          <dt class="text-fg-3">Org default</dt>
          <dd class="font-mono text-fg-1">{{ state?.org_default?.replace("_", " ") ?? "—" }}</dd>
        </div>
        <div v-for="override in overrides" :key="override.agent" class="flex items-center justify-between gap-3">
          <dt class="min-w-0 truncate text-fg-3">{{ override.agent }}</dt>
          <dd class="flex-none font-mono text-fg-1">{{ override.mode }}</dd>
        </div>
        <div class="flex items-center justify-between gap-3">
          <dt class="text-fg-3">Reveal</dt>
          <dd class="text-fg-1">{{ state?.reveal_audited ? "audited" : "not audited" }}</dd>
        </div>
        <div class="flex items-center justify-between gap-3">
          <dt class="text-fg-3">PII</dt>
          <dd class="text-fg-1">{{ state?.pii_redacted ? "redacted" : "not redacted" }}</dd>
        </div>
      </dl>
      <DropdownMenuSeparator />
      <div class="flex flex-col gap-1.5 px-2 py-1.5">
        <IxProposedChip subject="capture policy" />
        <p class="text-2xs leading-4 text-fg-3">
          No route serves the policy yet. The chip shows the documented org default, never an assumed mode.
        </p>
      </div>
    </DropdownMenuContent>
  </DropdownMenu>
</template>

<style scoped>
.ix-topbar-control {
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

.ix-topbar-control:hover {
  border-color: var(--ix-line-strong);
  background: var(--ix-raised);
}

.ix-topbar-chevron {
  color: var(--ix-fg-3);
}
</style>
