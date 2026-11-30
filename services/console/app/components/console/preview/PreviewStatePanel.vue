<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxVerdict from "@/components/console/IxVerdict.vue"
import {
  PREVIEW_STATE_LABELS,
  PREVIEW_STATE_MEANING,
  isPreviewStateOverride,
  type PreviewState,
} from "@/lib/preview-state"

/**
 * Renders one of the design's surface states over a preview page (board 05).
 *
 * A preview surface normally renders its labelled fixture. This component exists
 * so the other states the design specifies — skeleton, empty, failed read,
 * 401/403, unavailable — exist as real render paths instead of prose, and so a
 * reader can be shown each one with `?state=`.
 *
 * It is deliberately loud about what it is: any state other than `fixture`
 * carries a "State preview" chip and a sentence saying no request was made. A
 * design state must never be mistaken for a live failure.
 *
 * The page supplies the fixture body through the default slot and its own
 * row-shaped skeleton through `skeleton`; nothing here invents rows.
 */
const props = withDefaults(
  defineProps<{
    state: PreviewState
    /** Surface label used in the copy, e.g. "Budgets". */
    surface: string
    /** Contract the read would use, or null when the surface has no served route. */
    contract?: string | null
    /** Request id a failed read returned; null on a preview override. */
    requestId?: string | null
    emptyTitle?: string
    emptyBody?: string
    errorTitle?: string
    retryLabel?: string
    /** Verdict tone for `unavailable`; 401/403 are always `unavailable`. */
    tone?: "healthy" | "attention" | "down" | "unknown" | "preview" | "unavailable"
  }>(),
  {
    contract: null,
    requestId: null,
    emptyTitle: undefined,
    emptyBody: undefined,
    errorTitle: undefined,
    retryLabel: "Retry",
    tone: "unavailable",
  },
)

const emit = defineEmits<{ retry: [] }>()

const override = computed(() => isPreviewStateOverride(props.state))
const label = computed(() => PREVIEW_STATE_LABELS[props.state])
const meaning = computed(() => PREVIEW_STATE_MEANING[props.state])

const verdictTone = computed(() => {
  if (props.state === "empty") return "unknown" as const
  if (props.state === "error") return "down" as const
  return props.tone
})

const title = computed(() => {
  if (props.state === "empty") return props.emptyTitle ?? `No ${props.surface.toLowerCase()} rows match this view`
  if (props.state === "error") return props.errorTitle ?? `${props.surface} read failed`
  if (props.state === "unauthorized") return `An operator session is required to read ${props.surface.toLowerCase()}`
  if (props.state === "forbidden") return `This session cannot read ${props.surface.toLowerCase()}`
  return `${props.surface} is unavailable`
})

const body = computed(() => {
  const tail = override.value
    ? `This is the design's ${label.value.toLowerCase()} state rendered over the fixture surface. No request was made and no figure here is live.`
    : meaning.value
  if (props.state === "empty") {
    return props.emptyBody ?? `Clear or change the filters to widen the search. ${tail}`
  }
  if (props.state === "error") return `The read failed before returning a usable payload. ${tail}`
  if (props.state === "unauthorized") return `Sign in with a session that can read this organization. No fixture rows are substituted. ${tail}`
  if (props.state === "forbidden") {
    return `The signed-in session lacks this read's grant. Signing in again does not grant it; an owner has to change the role. ${tail}`
  }
  return `The read did not resolve. Showing nothing rather than old data. ${tail}`
})

const meta = computed(() => {
  const contract = props.contract ?? "no served contract"
  const request = props.requestId ? `request ${props.requestId}` : "no request issued"
  return `${contract} · ${request}`
})

const canRetry = computed(() => ["error", "unavailable", "unauthorized", "forbidden"].includes(props.state))
</script>

<template>
  <div v-if="state === 'skeleton'" class="flex min-w-0 flex-col gap-3">
    <IxChip dashed mono>State preview · {{ label }}</IxChip>
    <slot name="skeleton">
      <div class="ix-panel" aria-busy="true" aria-live="polite">
        <p class="sr-only">Reading {{ surface }}</p>
        <div class="flex flex-col gap-2 p-4">
          <span v-for="index in 6" :key="index" class="h-4 animate-pulse rounded bg-raised" :style="{ width: `${92 - index * 7}%` }" />
        </div>
      </div>
    </slot>
  </div>

  <div v-else-if="state === 'fixture'" class="flex min-w-0 flex-col gap-3">
    <slot />
  </div>

  <div v-else class="flex min-w-0 flex-col gap-2">
    <div class="flex flex-wrap items-center gap-2">
      <IxChip dashed mono>State preview · {{ label }}</IxChip>
      <span class="text-[0.6875rem] leading-4 text-fg-3">
        Not a live read. The surface is still a preview; this only renders the design's state.
      </span>
    </div>
    <slot name="state-extra" />
    <IxVerdict
      :tone="verdictTone"
      :eyebrow="override ? 'Design state preview' : 'Live operator read'"
      :title="title"
      :body="body"
      :meta="meta"
      :sign-in="state === 'unauthorized'"
    >
      <template v-if="canRetry" #actions>
        <button type="button" class="ix-button-secondary" @click="emit('retry')">{{ retryLabel }}</button>
      </template>
    </IxVerdict>
  </div>
</template>
