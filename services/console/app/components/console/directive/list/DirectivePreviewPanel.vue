<script setup lang="ts">
import { computed } from "vue"
import { ArrowUpRight } from "@lucide/vue"
import IxChip from "@/components/ix/IxChip.vue"
import IxKv from "@/components/ix/IxKv.vue"
import IxNotExposed from "@/components/ix/IxNotExposed.vue"
import IxSourceLabel from "@/components/ix/IxSourceLabel.vue"
import DirectiveStateBadge from "../DirectiveStateBadge.vue"
import { formatGovernStamp } from "@/lib/govern-format"
import {
  DIRECTIVE_LIST_CONTRACT,
  INJECTION_MODE_LABELS,
  type DirectiveRow,
} from "@/lib/directive-view"

/** Structural copy of `IxKvItem`, so this component needs no type import from an SFC. */
type KvItem = {
  label: string
  value: string | number
  mono?: boolean
  tone?: "default" | "ok" | "warn" | "crit" | "muted"
}

/**
 * The Directives preview panel (board 31, right column).
 *
 * Every row is either a served field or a dashed not-exposed marker: the list
 * contract carries version identity, the live pointer, counters and timestamps,
 * and it carries no instruction text, no usage and no percentile. The `Why` line
 * says which of those the panel is missing, so a reader is never left to infer
 * that an empty area means zero.
 */
const props = defineProps<{ row: DirectiveRow | null; returnTo: string }>()

const href = computed(() =>
  props.row
    ? `/directives/${encodeURIComponent(props.row.id)}?return=${encodeURIComponent(props.returnTo)}`
    : "#",
)

const items = computed<KvItem[]>(() => {
  const row = props.row
  if (!row) return []
  const list: KvItem[] = [
    { label: "Directive id", value: row.id, mono: true },
    { label: "Agent id", value: row.agentId, mono: true },
    { label: "Injection", value: INJECTION_MODE_LABELS[row.injectionMode as keyof typeof INJECTION_MODE_LABELS] ?? row.injectionMode },
    { label: "Versions", value: row.versionCount, mono: true },
    {
      label: "Live version",
      value: row.activeVersionNum === null ? "None published" : `v${row.activeVersionNum}`,
      mono: true,
      tone: row.activeVersionNum === null ? "muted" : "ok",
    },
    { label: "Last version", value: row.lastVersionLabel, mono: true },
    { label: "Updated", value: row.updatedLabel, mono: true },
  ]
  return list
})

const why = computed(() => {
  if (!props.row) return null
  return "Why · the list contract carries version identity, the live pointer, counters and timestamps. Instruction text, per-directive usage and per-version percentiles are separate contracts, so this preview stops at metadata."
})
</script>

<template>
  <div class="flex min-w-0 flex-col gap-3">
    <template v-if="row">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div class="flex min-w-0 items-center gap-2">
          <span
            class="flex size-6 shrink-0 items-center justify-center rounded-md border border-line-subtle bg-raised font-mono text-[0.6875rem] font-semibold text-fg-2"
            aria-hidden="true"
          >
            {{ row.agentName.slice(0, 1).toUpperCase() }}
          </span>
          <div class="min-w-0">
            <p class="truncate text-sm font-medium text-fg-1">{{ row.agentName }}</p>
            <p class="truncate font-mono text-[0.6875rem] leading-4 text-fg-3">{{ row.agentSlug }}</p>
          </div>
        </div>
        <NuxtLink
          :to="href"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-xs"
          aria-label="Open this directive"
        >
          Open
          <ArrowUpRight :size="13" :stroke-width="2" aria-hidden="true" />
        </NuxtLink>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <DirectiveStateBadge :is-active="row.isActive" :active-version-num="row.activeVersionNum" />
        <IxChip mono dashed>{{ row.published === "yes" ? "pointer published" : "no pointer" }}</IxChip>
      </div>

      <IxKv :items="items" label="Directive metadata" />

      <div class="flex flex-col gap-1.5">
        <IxNotExposed
          label="Instruction text"
          reason="no served route for instruction bodies"
          source="operator.directives.content"
        />
        <IxNotExposed
          label="Sessions, 7 d"
          reason="the list contract carries no usage"
          source="operator.directives.usage"
        />
        <IxNotExposed
          label="p95 on live version"
          reason="no per-version percentile is served"
          source="operator.directives.version-metrics"
        />
      </div>

      <p class="text-[0.6875rem] leading-4 text-fg-3">{{ why }}</p>

      <p class="border-t border-line-subtle pt-2">
        <IxSourceLabel :source="DIRECTIVE_LIST_CONTRACT" />
        <span class="ml-2 font-mono text-[0.625rem] text-fg-3">read {{ formatGovernStamp(row.updatedAt) }}</span>
      </p>
    </template>

    <p v-else class="text-xs leading-5 text-fg-3">
      No directive is selected. Choose a row to preview its metadata, or press <kbd class="rounded border border-line px-1 font-mono text-[0.625rem]">j</kbd>
      to move.
    </p>
  </div>
</template>
