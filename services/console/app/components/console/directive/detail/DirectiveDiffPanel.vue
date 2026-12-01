<script setup lang="ts">
import { computed } from "vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxProposedChip from "@/components/ix/IxProposedChip.vue"
import {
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
 * proposed directive-content contract: the chip travels with the text. When the
 * proposal describes a different record the text is withheld — a diff that is not
 * this directive's would be a false statement about it — and one clause says so.
 */
const props = defineProps<{
  proposed: ProposedDirective
  detail: PublicOperatorDirectiveDetail | null
  coverage: DirectiveCoverage
  mismatch: string | null
}>()

const lines = computed(() => directiveDiffLines(props.proposed.diff))
const title = computed(() => {
  if (props.coverage.pair) return `v${props.coverage.pair.from} → v${props.coverage.pair.to}`
  return proposedDiffTitle(props.proposed.diff)
})
const readable = computed(() => props.mismatch === null)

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

    <p v-if="!readable" class="text-xs leading-5 text-fg-3">Proposed text describes a different directive.</p>

    <div
      v-else
      class="ix-scroll max-h-72 min-w-0 overflow-auto rounded-md border border-line bg-canvas"
      tabindex="0"
      role="region"
      aria-label="Text diff"
    >
      <ol class="flex flex-col font-mono text-[0.75rem] leading-5" aria-label="Text diff">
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
  </IxPanel>
</template>
