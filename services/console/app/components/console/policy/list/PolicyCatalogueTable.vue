<script setup lang="ts">
import { ChevronRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import { formatGovernShortDate } from "@/lib/govern-format"
import { policyRuleDetailHref } from "@/lib/govern-query"
import type { PolicyCatalogueRow } from "@/lib/policy-view"

/**
 * Board 33's policy catalogue, six columns as drawn:
 * Policy · Scope · Version · Agents bound · Changed · State.
 *
 * A row is a policy and the sub-line is what it covers. Every value is the
 * fixture's; nothing is derived into an extra column. Links carry the selected
 * snapshot and the list return target; below `lg` the same rows render as cards
 * so the table does not scroll the page sideways.
 */
const props = withDefaults(
  defineProps<{
    rows: PolicyCatalogueRow[]
    selectedId: string | null
    snapshotId: string
    returnTo: string
    loading?: boolean
  }>(),
  { loading: false },
)

const emit = defineEmits<{ select: [id: string] }>()

// A scrollable catalogue is intentionally keyboard focusable (WCAG
// scrollable-region-focusable); bound this way because the wrapper is a native
// section, not an interactive control.
const scrollRegionFocus = { tabindex: "0" } as const

function ruleHref(row: PolicyCatalogueRow): string {
  const href = policyRuleDetailHref(row.ruleId, { tab: "overview", snapshot: props.snapshotId, rev: null })
  return `${href}${href.includes("?") ? "&" : "?"}return=${encodeURIComponent(props.returnTo)}`
}

function stateTone(row: PolicyCatalogueRow): "ok" | "warn" {
  return row.state === "enforced" ? "ok" : "warn"
}

function onRowKeydown(id: string, event: KeyboardEvent): void {
  if (event.target instanceof HTMLElement && event.target.closest("a, button")) return
  if (event.key !== "Enter" && event.key !== " ") return
  event.preventDefault()
  event.stopPropagation()
  emit("select", id)
}
</script>

<template>
  <div class="flex min-w-0 flex-col">
    <div class="flex flex-col gap-2 p-2 lg:hidden" aria-label="Policy catalogue on this viewport">
      <template v-if="loading">
        <div v-for="index in 5" :key="`skeleton-${index}`" aria-hidden="true" class="rounded-lg border border-line-subtle bg-surface p-3">
          <span class="block h-3 w-1/2 animate-pulse rounded bg-raised" />
          <span class="mt-1.5 block h-2.5 w-1/3 animate-pulse rounded bg-raised" />
        </div>
      </template>
      <article
        v-for="row in loading ? [] : rows"
        :key="row.id"
        :aria-label="`Open policy ${row.label}`"
        :data-selected="selectedId === row.id ? 'true' : undefined"
        class="rounded-lg border border-line-subtle bg-surface p-3 transition-colors data-[selected=true]:bg-raised data-[selected=true]:shadow-[inset_3px_0_0_var(--ix-oxide)]"
        @click="emit('select', row.id)"
        @keydown="onRowKeydown(row.id, $event)"
      >
        <button
          type="button"
          data-policy-select
          class="sr-only focus:not-sr-only focus:relative focus:z-10 focus:mb-1 focus:inline-flex focus:h-6 focus:items-center focus:rounded focus:border focus:border-line-strong focus:bg-surface focus:px-2 focus:text-xs focus:text-fg-1"
          :aria-label="`Select ${row.label}`"
          @click.stop="emit('select', row.id)"
        >
          Select
        </button>
        <NuxtLink
          :to="ruleHref(row)"
          class="block min-w-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          @click.stop
        >
          <span class="flex items-start justify-between gap-2">
            <span class="min-w-0">
              <span class="block truncate text-xs font-medium text-fg-1">{{ row.label }}</span>
              <span class="mt-0.5 block truncate text-[0.6875rem] text-fg-3">{{ row.description }}</span>
            </span>
            <ChevronRight :size="14" :stroke-width="1.8" class="mt-0.5 shrink-0 text-fg-3" aria-hidden="true" />
          </span>
          <span class="mt-2 flex flex-wrap items-center gap-1.5">
            <IxBadge :tone="stateTone(row)" :detail="row.state === 'audit only' ? 'audit' : undefined">
              {{ row.state }}
            </IxBadge>
          </span>
          <span class="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[0.6875rem] leading-4 text-fg-3">
            <span class="min-w-0 truncate">Scope <span class="font-mono text-fg-2">{{ row.scope }}</span></span>
            <span class="min-w-0 truncate">Version <span class="font-mono text-fg-2">{{ row.version }}</span></span>
            <span class="min-w-0 truncate">Agents bound <span class="font-mono tabular-nums text-fg-2">{{ row.agentsBound }}</span></span>
            <span class="min-w-0 truncate">Changed <span class="font-mono text-fg-2">{{ formatGovernShortDate(row.changedAt) }}</span></span>
          </span>
        </NuxtLink>
      </article>
    </div>

    <section
      v-bind="scrollRegionFocus"
      class="ix-scroll hidden min-w-0 overflow-x-auto lg:block"
      aria-label="Policy catalogue"
    >
      <table class="w-full min-w-[46rem] border-collapse text-[0.84375rem]" aria-label="Policy catalogue">
        <caption class="sr-only">
          Policies in force for the current snapshot.
        </caption>
        <thead>
          <tr class="border-b border-line">
            <th scope="col" class="h-8 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Policy</th>
            <th scope="col" class="h-8 w-[9.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Scope</th>
            <th scope="col" class="h-8 w-[8rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Version</th>
            <th scope="col" class="h-8 w-[7rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Agents bound</th>
            <th scope="col" class="h-8 w-[8rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Changed</th>
            <th scope="col" class="h-8 w-[6.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">State</th>
          </tr>
        </thead>
        <tbody>
          <template v-if="loading">
            <tr v-for="index in 5" :key="`skeleton-${index}`" aria-hidden="true" class="border-b border-line-subtle">
              <td colspan="6" class="px-3 py-3">
                <span class="block h-3 w-1/3 animate-pulse rounded bg-raised" />
                <span class="mt-1.5 block h-2.5 w-1/5 animate-pulse rounded bg-raised" />
              </td>
            </tr>
          </template>
          <tr
            v-for="row in loading ? [] : rows"
            :key="row.id"
            :aria-label="`Open ${row.label}`"
            :aria-selected="selectedId === row.id ? 'true' : undefined"
            :data-selected="selectedId === row.id ? 'true' : undefined"
            class="h-14 cursor-pointer border-b border-line-subtle transition-colors last:border-b-0 hover:bg-raised/40 data-[selected=true]:bg-raised data-[selected=true]:shadow-[inset_3px_0_0_var(--ix-oxide)]"
            @click="emit('select', row.id)"
            @keydown="onRowKeydown(row.id, $event)"
          >
            <td class="px-3 py-2">
              <button
                type="button"
                data-policy-select
                class="sr-only focus:not-sr-only focus:relative focus:z-10 focus:mb-1 focus:inline-flex focus:h-6 focus:items-center focus:rounded focus:border focus:border-line-strong focus:bg-surface focus:px-2 focus:text-xs focus:text-fg-1"
                :aria-label="`Select ${row.label}`"
                @click.stop="emit('select', row.id)"
              >
                Select
              </button>
              <NuxtLink
                :to="ruleHref(row)"
                class="block min-w-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                @click.stop
              >
                <span class="block truncate text-[0.8125rem] font-medium text-fg-1">{{ row.label }}</span>
                <span class="mt-0.5 block truncate text-xs leading-4 text-fg-3">{{ row.description }}</span>
              </NuxtLink>
            </td>
            <td class="px-3 py-2"><span class="font-mono text-xs whitespace-nowrap text-fg-2">{{ row.scope }}</span></td>
            <td class="px-3 py-2"><span class="font-mono text-xs text-fg-1">{{ row.version }}</span></td>
            <td class="px-3 py-2"><span class="font-mono text-xs text-fg-2 tabular-nums">{{ row.agentsBound }}</span></td>
            <td class="px-3 py-2">
              <span class="font-mono text-xs whitespace-nowrap text-fg-3">{{ formatGovernShortDate(row.changedAt) }}</span>
            </td>
            <td class="px-3 py-2">
              <IxBadge :tone="stateTone(row)" :detail="row.state === 'audit only' ? 'audit' : undefined">
                {{ row.state }}
              </IxBadge>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>
