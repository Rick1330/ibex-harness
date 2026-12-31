<script setup lang="ts">
import IxBadge from "@/components/ix/IxBadge.vue"
import { formatGovernShortDate } from "@/lib/govern-format"
import type { PolicyCatalogueRow } from "@/lib/policy-view"

/**
 * Board 33's policy catalogue, six columns as drawn:
 * Policy · Scope · Version · Agents bound · Changed · State.
 *
 * A row is a policy and the sub-line is what it covers. Every value is the
 * fixture's; nothing is derived into an extra column.
 */
withDefaults(
  defineProps<{
    rows: PolicyCatalogueRow[]
    selectedId: string | null
    loading?: boolean
  }>(),
  { loading: false },
)

const emit = defineEmits<{ select: [id: string] }>()

function ruleHref(row: PolicyCatalogueRow): string {
  return `/policies/rules/${encodeURIComponent(row.ruleId)}`
}

function stateTone(row: PolicyCatalogueRow): "ok" | "warn" {
  return row.state === "enforced" ? "ok" : "warn"
}
</script>

<template>
  <div class="ix-scroll min-w-0 overflow-x-auto" role="region" aria-label="Policy catalogue" tabindex="0">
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
          :data-selected="selectedId === row.id ? 'true' : undefined"
          class="h-14 cursor-pointer border-b border-line-subtle transition-colors last:border-b-0 hover:bg-raised/40 data-[selected=true]:bg-oxide-tint"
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
  </div>
</template>
