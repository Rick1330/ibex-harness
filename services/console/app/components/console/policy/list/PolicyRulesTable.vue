<script setup lang="ts">
import { computed } from "vue"
import { ChevronRight } from "@lucide/vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import { formatGovernNumber, formatGovernShortDate } from "@/lib/govern-format"
import { policyRuleDetailHref } from "@/lib/govern-query"
import { POLICY_EFFECT_LABELS } from "@/lib/policy-preview"
import type { PolicyDefinitionRow } from "@/lib/policy-view"

/**
 * The rules behind the catalogue (boards 33/32).
 *
 * Two tables exist side by side on the index for one reason: the board's
 * catalogue is a policy, and a policy is carried by a rule revision. The
 * catalogue answers "what is configured"; this table answers "which revision,
 * firing how often". They share the facet filters above.
 *
 * The table keeps the frozen e2e contract: `table[aria-label="Policy rules in
 * force"]` on desktop, an `article[aria-label="Open policy rule …"]` card below
 * `lg`, and a row named `Open {label}` at desktop widths.
 */
const props = withDefaults(
  defineProps<{
    rows: PolicyDefinitionRow[]
    snapshotId: string
    returnTo: string
    loading?: boolean
  }>(),
  { loading: false },
)

const emit = defineEmits<{ select: [id: string] }>()

function ruleHref(row: PolicyDefinitionRow): string {
  const href = policyRuleDetailHref(row.id, { tab: "overview", snapshot: props.snapshotId, rev: null })
  return `${href}${href.includes("?") ? "&" : "?"}return=${encodeURIComponent(props.returnTo)}`
}

function effectTone(effect: PolicyDefinitionRow["effect"]): "crit" | "warn" | "info" | "neutral" | "memory" {
  if (effect === "deny") return "crit"
  if (effect === "require_approval") return "warn"
  if (effect === "redact" || effect === "wrap_as_data") return "info"
  if (effect === "tombstone") return "memory"
  return "neutral"
}

const total = computed(() => props.rows.length)
</script>

<template>
  <div class="flex min-w-0 flex-col">
    <div class="flex flex-col gap-2 p-2 lg:hidden" aria-label="Policy rules on this viewport">
      <template v-if="loading">
        <div v-for="index in 3" :key="`skeleton-${index}`" aria-hidden="true" class="rounded-lg border border-line-subtle bg-surface p-3">
          <span class="block h-3 w-1/2 animate-pulse rounded bg-raised" />
          <span class="mt-1.5 block h-2.5 w-1/3 animate-pulse rounded bg-raised" />
        </div>
      </template>
      <article
        v-for="row in loading ? [] : rows"
        :key="row.id"
        :aria-label="`Open policy rule ${row.label}`"
        class="rounded-lg border border-line-subtle bg-surface p-3"
      >
        <NuxtLink :to="ruleHref(row)" class="block min-w-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
          <span class="flex items-start justify-between gap-2">
            <span class="min-w-0">
              <span class="block truncate text-xs font-medium text-fg-1">{{ row.label }}</span>
              <span class="mt-0.5 block truncate font-mono text-[0.625rem] text-fg-3">
                {{ row.id }}@{{ row.revision.revision }} · {{ row.changedBy }}
              </span>
            </span>
            <ChevronRight :size="14" :stroke-width="1.8" class="mt-0.5 shrink-0 text-fg-3" aria-hidden="true" />
          </span>
          <span class="mt-2 flex flex-wrap items-center gap-1.5">
            <IxBadge :tone="effectTone(row.effect)">{{ POLICY_EFFECT_LABELS[row.effect] }}</IxBadge>
            <IxBadge :tone="row.state === 'enforced' ? 'ok' : 'warn'">{{ row.state }}</IxBadge>
            <span v-if="row.changed" class="ix-chip ix-chip-active">Changed</span>
          </span>
          <span class="mt-2 block text-[0.6875rem] text-fg-3">
            {{ row.area }} · effective {{ formatGovernShortDate(row.changedAt) }}
          </span>
        </NuxtLink>
      </article>
    </div>

    <div class="hidden min-w-0 overflow-x-auto lg:block" role="region" aria-label="Policy rules table" tabindex="0">
      <table class="w-full min-w-[54rem] border-collapse text-[0.84375rem]" aria-label="Policy rules in force">
        <caption class="sr-only">
          Rules in force in {{ snapshotId }}. Fired counts join the recorded decisions; a rule with no decision data
          shows Not reported rather than zero.
        </caption>
        <thead>
          <tr class="border-b border-line">
            <th scope="col" class="h-8 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Rule</th>
            <th scope="col" class="h-8 w-24 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Area</th>
            <th scope="col" class="h-8 w-36 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Effect</th>
            <th scope="col" class="h-8 w-28 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">State</th>
            <th scope="col" class="h-8 w-28 px-3 text-right text-xs font-medium whitespace-nowrap text-fg-3">Fired 7d</th>
            <th scope="col" class="h-8 w-32 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Changed</th>
            <th scope="col" class="h-8 w-9 px-3"><span class="sr-only">Open</span></th>
          </tr>
        </thead>
        <tbody>
          <template v-if="loading">
            <tr v-for="index in 6" :key="`skeleton-${index}`" aria-hidden="true" class="border-b border-line-subtle">
              <td colspan="7" class="px-3 py-3">
                <span class="block h-3 w-1/3 animate-pulse rounded bg-raised" />
                <span class="mt-1.5 block h-2.5 w-1/5 animate-pulse rounded bg-raised" />
              </td>
            </tr>
          </template>
          <tr
            v-for="row in loading ? [] : rows"
            :key="row.id"
            :aria-label="`Open ${row.label}`"
            class="border-b border-line-subtle transition-colors last:border-b-0 hover:bg-raised/40"
            @click="emit('select', row.id)"
          >
            <td class="px-3 py-2">
              <div class="flex min-w-0 items-center gap-1.5">
                <NuxtLink
                  :to="ruleHref(row)"
                  class="max-w-72 truncate text-[0.8125rem] font-medium text-fg-1 underline-offset-3 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                  @click.stop
                >
                  {{ row.label }}
                </NuxtLink>
                <span
                  v-if="row.changed"
                  class="size-1.5 shrink-0 rounded-full bg-accent"
                  role="img"
                  title="Changed in this snapshot"
                  aria-label="Changed in this snapshot"
                />
              </div>
              <span class="mt-0.5 block truncate font-mono text-[0.625rem] leading-3 text-fg-3">
                {{ row.id }}@{{ row.revision.revision }} · {{ row.changedBy }}
              </span>
            </td>
            <td class="px-3 py-2"><span class="text-xs text-fg-2">{{ row.area }}</span></td>
            <td class="px-3 py-2">
              <IxBadge :tone="effectTone(row.effect)" :title="row.revision.condition">
                {{ POLICY_EFFECT_LABELS[row.effect] }}
              </IxBadge>
            </td>
            <td class="px-3 py-2">
              <IxBadge :tone="row.state === 'enforced' ? 'ok' : 'warn'">{{ row.state }}</IxBadge>
            </td>
            <td class="px-3 py-2 text-right">
              <template v-if="row.fired !== null">
                <span class="font-mono text-[0.8125rem] font-semibold text-fg-1 tabular-nums">{{
                  formatGovernNumber(row.fired)
                }}</span>
                <span class="ml-1.5 font-mono text-[0.625rem] whitespace-nowrap text-fg-3">{{ row.firedDelta }}</span>
              </template>
              <span v-else class="text-[0.6875rem] text-fg-3">Not reported</span>
            </td>
            <td class="px-3 py-2">
              <span class="block text-xs text-fg-2">{{ formatGovernShortDate(row.changedAt) }}</span>
              <span class="mt-0.5 block truncate text-[0.625rem] text-fg-3">{{ row.changedBy }}</span>
            </td>
            <td class="px-3 py-2 text-right">
              <NuxtLink
                :to="ruleHref(row)"
                class="inline-flex size-6 items-center justify-center rounded text-fg-3 hover:bg-raised hover:text-fg-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                :aria-label="`Open ${row.label}`"
                @click.stop
              >
                <ChevronRight :size="14" :stroke-width="1.9" aria-hidden="true" />
              </NuxtLink>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <footer class="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-subtle px-3 py-1.5 text-[0.6875rem] leading-4 text-fg-3">
      <span>{{ total }} rules in this snapshot.</span>
      <span class="ml-auto font-mono">{{ snapshotId }}</span>
    </footer>
  </div>
</template>
