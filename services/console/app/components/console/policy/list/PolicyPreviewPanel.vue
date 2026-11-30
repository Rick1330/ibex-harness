<script setup lang="ts">
import { computed } from "vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import type { PolicyPreviewData } from "@/lib/policy-content"

/**
 * Board 33's two side panels: the snapshot that was in force for one session, and
 * the diff that produced it.
 *
 * Both are illustrative fixtures. The panel header carries `Preview · fixtures`
 * (from `useSurfaceData`), and every value is read from `policySessionSnapshot`,
 * never recomputed. Long values wrap instead of being clipped: the board's panel
 * is 470px wide, the console's third column is narrower, and a truncated
 * `full_content (override)` would read as a different value.
 *
 * The diff carries a sign and a word in its accessible text, so added and removed
 * lines never rely on colour.
 */
const props = defineProps<{ data: PolicyPreviewData }>()

const snapshot = computed(() => props.data.sessionSnapshot)
const diff = computed(() => props.data.diff)

const snapshotRows = computed(() => [
  {
    label: "Capture",
    value: `${snapshot.value.capture.mode}${snapshot.value.capture.overridden ? " (override)" : ""}`,
  },
  { label: "Retention", value: `${snapshot.value.retentionDays} d` },
  {
    label: "Memory write",
    value: `${snapshot.value.memoryWrite.categories.join(", ")} · conf ≥ ${snapshot.value.memoryWrite.confidenceFloor.toFixed(2)}`,
  },
  { label: "Tools", value: snapshot.value.tools.join(", ") },
])

const title = computed(() => `Diff v${diff.value.fromVersion} → v${diff.value.toVersion}`)
const sub = computed(() => "capture policy")

function lineSign(kind: "same" | "added" | "removed"): string {
  if (kind === "added") return "+"
  if (kind === "removed") return "−"
  return " "
}

function lineLabel(kind: "same" | "added" | "removed"): string {
  if (kind === "added") return "Added"
  if (kind === "removed") return "Removed"
  return "Unchanged"
}
</script>

<template>
  <div class="flex min-w-0 flex-col gap-4">
    <IxPanel title="Snapshot for a session" :heading-level="3">
      <template #actions>
        <IxChip mono dashed>Preview · fixtures</IxChip>
      </template>
      <p class="text-xs leading-4 text-fg-3">
        Snapshot in force for session <span class="font-mono text-fg-2">{{ snapshot.sessionId }}</span>,
        {{ formatGovernStamp(snapshot.at) }}
      </p>
      <dl class="mt-2 flex flex-col">
        <div
          v-for="row in snapshotRows"
          :key="row.label"
          class="grid grid-cols-[4.5rem_minmax(0,1fr)] items-start gap-2 border-b border-line-subtle py-2 last:border-b-0"
        >
          <dt class="text-xs text-fg-3">{{ row.label }}</dt>
          <dd class="min-w-0 font-mono text-[0.71875rem] leading-4 break-words text-fg-1">{{ row.value }}</dd>
        </div>
      </dl>
    </IxPanel>

    <IxPanel :title="title" :sub="sub" :heading-level="3">
      <p class="mb-2 text-xs text-fg-3">{{ formatGovernStamp(diff.at) }} by {{ diff.by }}</p>
      <pre
        class="ix-scroll overflow-x-auto rounded-lg border border-line bg-canvas px-3 py-2.5 font-mono text-[0.6875rem] leading-5 text-fg-2"
        aria-label="Diff lines"
        tabindex="0"
      ><span
        v-for="(line, index) in diff.lines"
        :key="index"
        class="block whitespace-pre-wrap [overflow-wrap:anywhere]"
        :data-diff="line.kind"
      ><span class="select-none text-fg-3" aria-hidden="true">{{ lineSign(line.kind) }} </span><span class="sr-only">{{ lineLabel(line.kind) }}: </span>{{ line.text }}</span></pre>
    </IxPanel>
  </div>
</template>

<style scoped>
[data-diff="added"] {
  background: var(--ix-ok-tint);
  color: var(--ix-ok-ink);
}

[data-diff="removed"] {
  background: var(--ix-crit-tint);
  color: var(--ix-crit-ink);
}
</style>
