<script setup lang="ts">
import { ref } from "vue"
import GovernAboutPopover from "@/components/console/govern/primitives/GovernAboutPopover.vue"
import GovernDataSourceChip from "@/components/console/govern/primitives/GovernDataSourceChip.vue"

type DataState = "live" | "partial" | "illustrative"

type AboutNote = { lead: string; body: string }

const props = withDefaults(
  defineProps<{
    title: string
    state?: DataState
    verdict: string
    contract: string
    scope: string
    range: string
    coverage?: string
    observed?: string | null
    request?: string | null
    phase?: string
    claim?: string
    notes?: AboutNote[]
    access?: string
    crossLink?: { text: string; href: string; label: string } | null
    /** Render the page title in the mono identifier voice (record-id titles). */
    titleMono?: boolean
  }>(),
  {
    state: "illustrative",
    coverage: "",
    observed: undefined,
    request: undefined,
    phase: undefined,
    claim: undefined,
    notes: () => [],
    access: undefined,
    crossLink: null,
    titleMono: false,
  },
)

const about = ref<InstanceType<typeof GovernAboutPopover> | null>(null)

function openAbout(): void {
  about.value?.open()
}

defineExpose({ openAbout })
</script>

<template>
  <header class="flex flex-col gap-3">
    <div class="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
      <div class="min-w-0 flex-1">
        <slot name="back" />
        <slot name="eyebrow" />
        <h1
          class="ix-page-title max-w-3xl text-balance break-words text-fg-1"
          :class="{ 'font-mono': titleMono }"
          tabindex="-1"
          data-page-title
        >
          {{ props.title }}
        </h1>
        <p v-if="crossLink" class="mt-1 text-xs leading-5 text-fg-3">
          {{ crossLink.text }}
          <NuxtLink :to="crossLink.href" class="ix-link font-medium">{{ crossLink.label }}</NuxtLink>
        </p>
      </div>

      <div class="flex shrink-0 flex-wrap items-center gap-2 max-sm:w-full">
        <GovernDataSourceChip :state="state" @open="openAbout" />
        <GovernAboutPopover
          ref="about"
          :state="state"
          :verdict="verdict"
          :contract="contract"
          :scope="scope"
          :range="range"
          :coverage="coverage"
          :observed="observed"
          :request="request"
          :phase="phase"
          :claim="claim"
          :notes="notes"
          :access="access"
        />
        <slot name="actions" />
      </div>
    </div>
    <slot />
  </header>
</template>
