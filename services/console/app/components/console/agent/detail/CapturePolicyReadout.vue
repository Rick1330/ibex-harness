<script setup lang="ts">
import { computed, useId } from "vue"
import { Lock } from "@lucide/vue"
import { captureModeLabel, type EffectiveCapture } from "@/lib/agent-detail"

/**
 * The capture policy, read-only (board 30).
 *
 * A two-state control showing the **effective** mode — not an editor. The inputs
 * are disabled and the group is described by the sentence under it, so the page
 * cannot be mistaken for a place where the policy changes; edits happen in the
 * control plane. The source of the effective value (agent override or
 * organization default) is printed, so the selected state is explainable.
 */
const props = defineProps<{ capture: EffectiveCapture }>()

const group = useId()
const descriptionId = `${group}-description`

const overrideLabel = computed(() => {
  if (!props.capture.overrideKey) return "Organization default; no agent override."
  return `Agent override (${props.capture.overrideKey}).`
})
</script>

<template>
  <fieldset class="flex min-w-0 flex-col gap-2 border-0 p-0" :aria-describedby="descriptionId">
    <legend class="ix-label mb-1 flex items-center gap-1.5">
      <Lock :size="12" :stroke-width="1.9" aria-hidden="true" />
      Effective
    </legend>
    <div class="grid grid-cols-2 gap-2">
      <label
        v-for="mode in (['metadata_only', 'full_content'] as const)"
        :key="mode"
        class="flex h-9 items-center gap-2 rounded-md border px-2.5 font-mono text-[0.75rem]"
        :class="
          capture.effective === mode
            ? 'border-accent bg-accent-tint text-fg-1'
            : 'border-line bg-raised text-fg-3'
        "
      >
        <input
          type="radio"
          :name="group"
          :value="mode"
          :checked="capture.effective === mode"
          disabled
          class="size-3 accent-accent"
          :aria-describedby="descriptionId"
        >
        {{ captureModeLabel(mode) }}
      </label>
    </div>
    <p :id="descriptionId" class="text-[0.6875rem] leading-4 text-fg-3">
      {{ overrideLabel }} Organization default is {{ captureModeLabel(capture.orgDefault) }}. Read-only: edits happen in
      the control plane.
    </p>
    <dl class="mt-1 flex flex-col">
      <div class="flex h-8 items-center justify-between gap-3 border-b border-line-subtle">
        <dt class="text-[0.84375rem] text-fg-3">Reveal</dt>
        <dd class="text-[0.84375rem] text-fg-1">{{ capture.audited ? "audited · reason required" : "not audited" }}</dd>
      </div>
      <div class="flex h-8 items-center justify-between gap-3">
        <dt class="text-[0.84375rem] text-fg-3">PII</dt>
        <dd class="text-[0.84375rem] text-fg-1">{{ capture.redacted ? "redacted" : "not redacted" }}</dd>
      </div>
    </dl>
  </fieldset>
</template>
