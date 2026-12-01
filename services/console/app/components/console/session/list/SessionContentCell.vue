<script setup lang="ts">
import { computed } from "vue"
import SessionProposedMark from "./SessionProposedMark.vue"
import { shortId } from "@/lib/session-list"
import type { SessionRow } from "@/lib/session-view"

/**
 * The Conversation cell (board 14; degradation per board 04).
 *
 * Two shapes, chosen by what exists to show — never by what the design drew:
 *
 * - the proposed conversation covers the row and the agent captures full content:
 *   the derived title (bold) over the last captured message, with a `proposed`
 *   mark so the claim travels with the text;
 * - otherwise: the session id and the metadata the read actually carries
 *   (`agent · turns · tokens · latency`). No reason sentence is printed: the
 *   board does not draw one.
 */
const props = defineProps<{ row: SessionRow; returnTo: string }>()

const href = computed(() => `/sessions/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}`)

const showContent = computed(() => props.row.content !== null && props.row.contentMode === "full_content")

const meta = computed(() =>
  [
    props.row.agentSlug ?? shortId(props.row.agentId),
    `${props.row.turnsLabel} ${props.row.turnsLabel === "1" ? "turn" : "turns"}`,
    `${props.row.tokensLabelShort} tok`,
    props.row.latencyLabel,
  ].join(" · "),
)

</script>

<template>
  <span class="flex min-w-0 flex-col gap-0.5">
    <template v-if="showContent && row.content">
      <span class="flex min-w-0 items-center gap-1.5">
        <NuxtLink
          :to="href"
          class="truncate text-sm font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          :title="row.content.title"
        >
          {{ row.content.title }}
        </NuxtLink>
        <SessionProposedMark />
      </span>
      <span v-if="row.content.snippet" class="truncate text-xs leading-4 text-fg-3" :title="row.content.snippet">
        {{ row.content.snippet }}
      </span>
    </template>

    <template v-else>
      <NuxtLink
        :to="href"
        class="w-fit truncate font-mono text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        :title="row.id"
      >
        {{ row.shortId }}
      </NuxtLink>
      <span class="truncate text-xs leading-4 text-fg-3" :title="meta">{{ meta }}</span>
    </template>
  </span>
</template>
