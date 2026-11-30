<script setup lang="ts">
import { computed } from "vue"
import { KeyRound } from "@lucide/vue"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import { formatGovernDate } from "@/lib/govern-format"
import type { ProviderModelRow, ProviderReadout } from "@/lib/provider-content"
import { providerCredentialLabel, providerRateLimitLabel } from "@/lib/provider-detail"

/**
 * The provider configuration readout (board 45, drawer).
 *
 * The board has no room for configuration, and the task of this panel is to say
 * what the console can and cannot show:
 * - a credential is reported as present or absent, with the scope and rotation
 *   window. Its value, and even its prefix, is never requested or rendered;
 * - rate-limit and routing state are named;
 * - the fields come from the proposed provider contract, so the panel carries a
 *   "Proposed contract" chip rather than presenting them as served.
 *
 * Read-only: no rotate, test, or edit control exists, because the console has no
 * write path.
 */
const props = defineProps<{
  open: boolean
  readout: ProviderReadout | null
  models: ProviderModelRow[]
}>()

const emit = defineEmits<{ "update:open": [open: boolean] }>()

const title = computed(() => (props.readout ? `${props.readout.providerId} configuration` : "Provider configuration"))
const credentialTone = computed(() => (props.readout?.credential === "present" ? "ok" : "crit"))
const rateLimitTone = computed(() => (props.readout?.rateLimitState === "ok" ? "ok" : "warn"))
const endpoints = computed(() =>
  props.readout
    ? [
        { label: "Endpoint", value: props.readout.endpoint, mono: true },
        { label: "Region", value: props.readout.region, mono: true },
      ]
    : [],
)
</script>

<template>
  <Sheet :open="open" @update:open="(value) => emit('update:open', value)">
    <SheetContent class="w-full sm:max-w-md">
      <SheetHeader class="gap-1">
        <SheetTitle class="text-base">{{ title }}</SheetTitle>
        <SheetDescription class="text-xs">
          Configuration, credential presence, rate-limit state and routing. Read-only.
        </SheetDescription>
      </SheetHeader>

      <div v-if="readout" class="flex flex-col gap-4 px-4 pb-6">
        <IxProposedChip subject="provider configuration" />

        <IxKv :items="endpoints" label="Provider endpoints" />

        <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
          <span class="text-xs text-fg-3">Credential</span>
          <span class="flex flex-col items-end gap-1">
            <IxBadge :tone="credentialTone">
              <KeyRound :size="12" :stroke-width="1.75" aria-hidden="true" />
              {{ providerCredentialLabel(readout.credential) }}
            </IxBadge>
            <span class="font-mono text-[0.6875rem] text-fg-3">scope {{ readout.credentialScope }}</span>
            <span class="text-[0.6875rem] text-fg-3">
              rotates {{ readout.rotationDueAt ? formatGovernDate(readout.rotationDueAt) : "on demand" }}
            </span>
          </span>
        </div>

        <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
          <span class="text-xs text-fg-3">Rate limit</span>
          <span class="flex flex-col items-end gap-1">
            <IxBadge :tone="rateLimitTone">{{ providerRateLimitLabel(readout.rateLimitState) }}</IxBadge>
            <span class="font-mono text-[0.6875rem] text-fg-3">
              {{ readout.rateLimitRpm.toLocaleString("en-US") }} rpm · {{ readout.rateLimitUsedPercent }}% used
            </span>
          </span>
        </div>

        <div class="flex items-start justify-between gap-3 border-b border-line-subtle pb-2">
          <span class="text-xs text-fg-3">Routing</span>
          <span class="flex flex-col items-end gap-1">
            <span class="text-xs text-fg-1">{{ readout.routingRole }}</span>
            <span class="font-mono text-[0.6875rem] text-fg-3">
              fallback {{ readout.routingFallback ?? "none" }}
            </span>
          </span>
        </div>

        <div>
          <p class="ix-label mb-2">Models on this provider</p>
          <ul class="flex flex-col gap-1.5">
            <li v-for="model in models" :key="model.id" class="flex items-center justify-between gap-3">
              <span class="font-mono text-xs text-fg-1">{{ model.model }}</span>
              <span class="text-[0.6875rem] text-fg-3">{{ model.roles }}</span>
            </li>
          </ul>
        </div>

        <p class="border-t border-line-subtle pt-3 text-[0.6875rem] leading-4 text-fg-3">
          A credential is never requested or rendered, not even a prefix. Presence, scope and the rotation
          window are the whole of what this console shows.
        </p>
      </div>
    </SheetContent>
  </Sheet>
</template>
