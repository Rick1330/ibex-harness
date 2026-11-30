<script setup lang="ts">
import { computed } from "vue"
import IxBadge from "@/components/ix/IxBadge.vue"
import { formatGovernShortDate } from "@/lib/govern-format"
import { POLICY_RESOLUTION_LABELS, type PolicyCatalogueRow, type PolicyResolution } from "@/lib/policy-view"

/**
 * Board 33's policy catalogue, six columns as drawn:
 * Policy · Scope · Version · Agents bound · Changed · State.
 *
 * Two derived columns follow them: the agents a policy binds (the design's
 * "effective for" chips) and the resolution the inspected session produces.
 * Runtime precedence is stated once in the footer rather than as a column of
 * "Not reported": the fixture does not carry an ordering, and a ranked column
 * would be an invented value.
 *
 * Colour is never the only signal: state and resolution are words, with the tone
 * only reinforcing them.
 */
const props = withDefaults(
  defineProps<{
    rows: PolicyCatalogueRow[]
    selectedId: string | null
    loading?: boolean
  }>(),
  { loading: false },
)

const emit = defineEmits<{ select: [id: string] }>()

const shortId = computed(() => props.selectedId)

function ruleHref(row: PolicyCatalogueRow): string {
  return `/policies/rules/${encodeURIComponent(row.ruleId)}`
}

function stateTone(row: PolicyCatalogueRow): "ok" | "warn" {
  return row.state === "enforced" ? "ok" : "warn"
}

function resolutionTone(resolution: PolicyResolution): "ok" | "info" | "neutral" {
  if (resolution === "in_force") return "ok"
  if (resolution === "overridden") return "info"
  return "neutral"
}
</script>

<template>
  <div class="ix-scroll min-w-0 overflow-x-auto" role="region" aria-label="Policy catalogue table" tabindex="0">
    <table class="w-full min-w-[46rem] border-collapse text-[0.84375rem]" aria-label="Policy catalogue">
      <caption class="sr-only">
        Policy catalogue for the current snapshot. Scope, version, bound agents and change date come from the rule
        that carries each policy's latest revision; precedence is not reported.
      </caption>
      <thead>
        <tr class="border-b border-line">
          <th scope="col" class="h-8 px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Policy</th>
          <th scope="col" class="h-8 w-[6.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Scope</th>
          <th scope="col" class="h-8 w-[3.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Version</th>
          <th scope="col" class="h-8 w-[5.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Agents bound</th>
          <th scope="col" class="h-8 w-[5.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Changed</th>
          <th scope="col" class="h-8 w-[5.5rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">State</th>
          <th scope="col" class="h-8 w-[7rem] px-3 text-left text-xs font-medium whitespace-nowrap text-fg-3">Effective for</th>
        </tr>
      </thead>
      <tbody>
        <template v-if="loading">
          <tr v-for="index in 5" :key="`skeleton-${index}`" aria-hidden="true" class="border-b border-line-subtle">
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
          :data-selected="shortId === row.id ? 'true' : undefined"
          class="cursor-pointer border-b border-line-subtle transition-colors last:border-b-0 hover:bg-raised/40 data-[selected=true]:bg-raised"
          @click="emit('select', row.id)"
        >
          <td class="px-3 py-2">
            <NuxtLink
              :to="ruleHref(row)"
              class="block min-w-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              @click.stop
            >
              <span class="block truncate text-[0.8125rem] font-medium text-fg-1">{{ row.label }}</span>
              <span class="mt-0.5 block truncate text-xs leading-4 text-fg-3">{{ row.description }}</span>
            </NuxtLink>
          </td>
          <td class="px-3 py-2">
            <span
              class="font-mono text-xs whitespace-nowrap text-fg-2"
              :title="`Specificity: ${row.scope} (derived from the agents this policy binds)`"
            >{{ row.scope }}</span>
          </td>
          <td class="px-3 py-2"><span class="font-mono text-xs text-fg-1">{{ row.version }}</span></td>
          <td class="px-3 py-2"><span class="font-mono text-xs text-fg-2 tabular-nums">{{ row.agentsBound }}</span></td>
          <td class="px-3 py-2">
            <span class="font-mono text-xs whitespace-nowrap text-fg-3">{{ formatGovernShortDate(row.changedAt) }}</span>
          </td>
          <td class="px-3 py-2">
            <IxBadge :tone="stateTone(row)" :detail="row.state === 'audit only' ? 'audit' : undefined">
              {{ row.state }}
            </IxBadge>
            <IxBadge class="mt-1 block w-fit" :tone="resolutionTone(row.resolution)">
              {{ POLICY_RESOLUTION_LABELS[row.resolution] }}
            </IxBadge>
          </td>
          <td class="px-3 py-2">
            <div class="flex flex-wrap items-center gap-1">
              <span
                v-for="agent in row.effectiveFor.slice(0, 1)"
                :key="agent"
                class="inline-flex h-5 items-center whitespace-nowrap rounded border border-line-subtle px-1.5 font-mono text-[0.625rem] text-fg-2"
                :title="agent"
              >
                {{ agent.split(" · ")[0] }}
              </span>
              <span v-if="row.effectiveFor.length > 1" class="font-mono text-[0.625rem] text-fg-3">
                +{{ row.effectiveFor.length - 1 }}
              </span>
              <span v-if="row.effectiveFor.length === 0" class="text-[0.625rem] text-fg-3">No agent bound</span>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
    <footer class="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-subtle px-3 py-1.5 text-[0.6875rem] leading-4 text-fg-3">
      <span>
        Scope is the policy's specificity: <span class="font-mono">org default</span>,
        <span class="font-mono">org</span>, or <span class="font-mono">per agent</span>. Runtime precedence between
        policies is not reported by this fixture.
      </span>
    </footer>
  </div>
</template>
