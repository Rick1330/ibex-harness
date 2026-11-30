<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import IxDot from "@/components/ix/IxDot.vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxPanel from "@/components/ix/IxPanel.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import { versionHistoryRows } from "@/lib/directive-detail"
import { formatGovernNumber } from "@/lib/govern-format"
import type { PublicOperatorDirectiveDetail } from "~~/shared/operator/public"

/**
 * The Version history panel (board 32, left column).
 *
 * The board's rows carry a change note; the served contract carries identity
 * only, so the note is replaced by the state the pointer proves — live,
 * previous, retired — and a single dashed row under the list names the note.
 * Digest prefix and byte size are shown because they are served, and they are
 * labelled as identity, not as a verifier.
 */
const props = defineProps<{ detail: PublicOperatorDirectiveDetail }>()

const rows = computed(() => versionHistoryRows(props.detail))
</script>

<template>
  <IxPanel title="Version history" :sub="`append-only · ${formatGovernNumber(detail.version_count)} versions`">
    <ol class="ix-scroll flex max-h-[30rem] flex-col overflow-auto pr-1">
      <li
        v-for="row in rows"
        :key="row.key"
        class="flex items-start gap-3 border-t border-line-subtle py-2.5 first:border-t-0 first:pt-0"
      >
        <IxDot :tone="row.isLive ? 'ok' : 'neutral'" class="mt-1.5" />
        <span class="w-9 shrink-0 font-mono text-sm font-medium text-fg-1">{{ row.versionLabel }}</span>
        <span class="flex min-w-0 flex-1 flex-col gap-0.5">
          <span class="flex flex-wrap items-center gap-1.5">
            <IxBadge v-if="row.isLive" tone="ok">{{ row.stateLabel }}</IxBadge>
            <IxChip v-else>{{ row.stateLabel }}</IxChip>
          </span>
          <span class="truncate font-mono text-[0.6875rem] leading-4 text-fg-3" :title="`Identity prefix, not a verifier`">
            {{ row.digest }} · {{ row.sizeLabel }}
          </span>
        </span>
        <span class="shrink-0 font-mono text-[0.75rem] text-fg-3" :title="row.publishedTitle">{{ row.publishedLabel }}</span>
      </li>
      <li v-if="rows.length === 0" class="py-2 text-xs text-fg-3">No version has been published for this directive.</li>
    </ol>

    <div class="mt-3 flex flex-col gap-2 border-t border-line-subtle pt-3">
      <IxNotExposed
        label="Change note"
        reason="the contract carries version identity, not a change summary"
        source="operator.directives.revisions"
      />
      <p v-if="detail.versions_truncated" class="text-[0.6875rem] leading-4 text-fg-3">
        The timeline is partial: the API returns the newest 200 versions plus the version the pointer names when it is
        older, so a rollback stays visible.
      </p>
      <IxSourceLabel source="operator.directives.get.v1 · versions" />
    </div>
  </IxPanel>
</template>
