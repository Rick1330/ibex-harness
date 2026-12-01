<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import {
  DIRECTIVE_CONTENT_CONTRACT,
  directiveDiffCounts,
  directiveDiffLines,
  proposedDiffTitle,
  type DirectiveCoverage,
  type ProposedDirective,
} from "@/lib/directive-content"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * The proposed text diff (board 32, middle column).
 *
 * No route serves instruction text, so this panel is the labelled fixture for the
 * proposed `v2-contracts/directive` contract: the chip travels with the text, and
 * when the proposal does not describe this record the mismatch line says so — the
 * same statement the agent directive tab prints. It is rendered only when the
 * live record resolved, so a failed read never falls back to it.
 */
const props = defineProps<{
  proposed: ProposedDirective
  detail: PublicOperatorDirectiveDetail | null
  coverage: DirectiveCoverage
  mismatch: string | null
}>()

const lines = computed(() => directiveDiffLines(props.proposed.diff))
const counts = computed(() => directiveDiffCounts(props.proposed.diff))
const title = computed(() => {
  if (props.coverage.pair) return `v${props.coverage.pair.from} → v${props.coverage.pair.to}`
  return proposedDiffTitle(props.proposed.diff)
})

function toneClass(tone: "same" | "added" | "removed"): string {
  // The ink tokens, not the status hue: `--ix-ok` / `--ix-crit` are tuned for
  // contrast on `surface`, and on a 9% tint of themselves they measured 4.38:1
  // and 4.48:1 in the light theme. The `*-ink` pair exists for exactly this
  // (text on its own tint) and is asserted in `tests/token-contrast.test.ts`.
  if (tone === "added") return "bg-diff-add-bg text-ok-ink"
  if (tone === "removed") return "bg-diff-remove-bg text-crit-ink"
  return "text-fg-2"
}
</script>

<template>
  <IxPanel :title="title" sub="text diff">
    <template #actions>
      <IxProposedChip subject="directive text" />
    </template>

    <p
      v-if="mismatch"
      class="mb-2 rounded-md border border-dashed border-line-strong px-2 py-1.5 text-[0.6875rem] leading-4 text-fg-3"
      role="note"
    >
      {{ mismatch }}
    </p>

    <div
      class="ix-scroll max-h-72 min-w-0 overflow-auto rounded-md border border-line bg-canvas"
      tabindex="0"
      role="region"
      aria-label="Proposed directive diff, scrollable"
    >
      <ol class="flex flex-col font-mono text-[0.75rem] leading-5" aria-label="Proposed directive diff">
        <li
          v-for="line in lines"
          :key="line.key"
          class="flex min-w-0 items-start gap-2 px-2"
          :class="toneClass(line.tone)"
        >
          <span class="w-6 shrink-0 text-right opacity-70" aria-hidden="true">{{ line.left ?? "" }}</span>
          <span class="w-6 shrink-0 text-right opacity-70" aria-hidden="true">{{ line.right ?? "" }}</span>
          <span class="w-3 shrink-0 font-semibold" aria-hidden="true">{{ line.sign }}</span>
          <span class="min-w-0 whitespace-pre-wrap">
            <span class="sr-only">{{ line.label }}: </span>{{ line.text }}
          </span>
        </li>
      </ol>
    </div>

    <dl class="mt-2 flex items-center gap-4 text-[0.6875rem] text-fg-3">
      <div class="flex items-center gap-1">
        <dt>added</dt>
        <dd class="font-mono text-fg-2">+{{ counts.added }}</dd>
      </div>
      <div class="flex items-center gap-1">
        <dt>removed</dt>
        <dd class="font-mono text-fg-2">−{{ counts.removed }}</dd>
      </div>
      <div class="ml-auto flex items-center gap-1">
        <dt>source</dt>
        <dd class="font-mono text-fg-2">{{ proposed.body.source }}</dd>
      </div>
    </dl>

    <p class="mt-2 border-t border-line-subtle pt-2">
      <IxSourceLabel :source="DIRECTIVE_CONTENT_CONTRACT" />
    </p>
  </IxPanel>
</template>
