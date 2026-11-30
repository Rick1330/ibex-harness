<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue"
import { Check, Copy, Download } from "@lucide/vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import {
  RAW_SEGMENTS,
  SOURCE_CONTRACTS,
  rawEnvelopeText,
  rawTurnsText,
  useSessionDetail,
  type RawSegmentId,
} from "@/lib/session-detail"
import { formatGovernNumber } from "@/lib/govern-format"

/**
 * The Raw tab (board 19).
 *
 * The block is the envelope the BFF returned, serialised as-is. Nothing is added:
 * the `turns` array is the only thing the Envelope view elides, and it says so in
 * the marker, because the Turns view renders it in full. The Content segment is
 * disabled: message text has no route and is gated by the capture policy.
 */
const read = useSessionDetail()
const session = computed(() => read.session)

const segment = ref<RawSegmentId>("envelope")
const text = computed(() => {
  if (!session.value) return ""
  return segment.value === "turns" ? rawTurnsText(session.value) : rawEnvelopeText(session.value)
})

const copyState = ref<"idle" | "copied">("idle")
let copyTimer: ReturnType<typeof setTimeout> | null = null

function flashCopied(): void {
  copyState.value = "copied"
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    copyState.value = "idle"
  }, 2_000)
}

async function copyJson(): Promise<void> {
  if (!import.meta.client) return
  try {
    await navigator.clipboard?.writeText(text.value)
    flashCopied()
  } catch {
    copyState.value = "idle"
  }
}

function download(): void {
  if (!import.meta.client || !session.value) return
  const blob = new Blob([text.value], { type: "application/json" })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = `session-${session.value.id}-${segment.value}.json`
  anchor.rel = "noopener"
  anchor.click()
  URL.revokeObjectURL(url)
}

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})

const sourceItems = computed(() => [
  ...SOURCE_CONTRACTS.map((item) => ({ label: item.label, value: item.value, mono: true })),
  {
    label: "Keys returned",
    value: session.value ? formatGovernNumber(Object.keys(session.value).length) : "0",
    mono: true,
  },
])
</script>

<template>
  <div role="tabpanel" aria-label="Raw" class="flex min-w-0 flex-col gap-4">
    <div class="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <IxPanel title="Response" sub="unmodified server envelope" class="min-w-0">
        <template #actions>
          <template v-for="entry in RAW_SEGMENTS" :key="entry.id">
            <IxChip
              v-if="entry.disabled"
              dashed
              :title="'Message content has no route and is gated by the capture policy'"
            >
              {{ entry.label }}<span class="text-[0.6875rem] text-fg-3"> · gated</span>
            </IxChip>
            <IxChip v-else as="button" :active="segment === entry.id" @click="segment = entry.id">
              {{ entry.label }}
            </IxChip>
          </template>
        </template>

        <div class="flex flex-col gap-2">
          <p class="text-[0.6875rem] leading-4 text-fg-3">
            {{ segment === "turns" ? "The turns array, in full." : "The session record with the turns array elided." }}
            Field names and values are the API's; no cost, revision or content field is added.
          </p>
          <pre
            class="ix-scroll max-h-[34rem] overflow-auto rounded-lg border border-line bg-canvas p-3 font-mono text-[0.75rem] leading-5 text-fg-2"
            :aria-label="`Session ${segment === 'turns' ? 'turns' : 'envelope'} JSON`"
            tabindex="0"
          >{{ text }}</pre>
          <div class="flex flex-wrap items-center gap-2">
            <button
              type="button"
              class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
              @click="copyJson"
            >
              <Check v-if="copyState === 'copied'" :size="13" :stroke-width="2" aria-hidden="true" />
              <Copy v-else :size="13" :stroke-width="2" aria-hidden="true" />
              {{ copyState === "copied" ? "Copied" : "Copy JSON" }}
            </button>
            <button
              type="button"
              class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
              @click="download"
            >
              <Download :size="13" :stroke-width="2" aria-hidden="true" />
              Download
            </button>
            <span class="sr-only" aria-live="polite">
              {{ copyState === "copied" ? "JSON copied to the clipboard" : "" }}
            </span>
          </div>
        </div>
      </IxPanel>

      <IxPanel title="Source contracts" sub="where each segment comes from">
        <IxKv :items="sourceItems" label="Source contracts" />
        <p class="mt-2 border-t border-line-subtle pt-2 text-[0.6875rem] leading-4 text-fg-3">
          A fetch timestamp is not in the envelope, so none is shown. The record's own <span class="font-mono">created_at</span>,
          <span class="font-mono">updated_at</span> and <span class="font-mono">completed_at</span> are the only stamps it
          carries.
        </p>
      </IxPanel>
    </div>
  </div>
</template>
