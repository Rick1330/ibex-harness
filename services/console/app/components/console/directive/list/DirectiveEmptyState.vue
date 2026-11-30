<script setup lang="ts">
import { computed } from "vue"
import { Inbox, SlidersHorizontal } from "@lucide/vue"
import IxQueryToken from "@/components/ix/IxQueryToken.vue"
import { serialiseClause, toTokens, type QueryState } from "@/lib/query"

/**
 * The two empty variants (board 05), plus the cursor-page case the keyset list
 * adds.
 *
 * - **first run** — nothing in the organization: a directive is created with its
 *   agent, so the page says that instead of implying that traffic is missing.
 * - **filters too narrow** — names every active filter and how many directives the
 *   most recent one is hiding, so a reader can undo one thing instead of all.
 * - **empty cursor page** — earlier pages may still hold directives.
 */
const props = defineProps<{
  variant: "first-run" | "filtered" | "cursor"
  state: QueryState
  /** Directives that remain if the last clause is removed. */
  withoutLast: number | null
}>()

const emit = defineEmits<{ action: [kind: "clear" | "first-page" | "remove-last"] }>()

const tokens = computed(() => toTokens(props.state))

const lastClause = computed(() => props.state.clauses[props.state.clauses.length - 1] ?? null)

const suggestion = computed(() => {
  if (!lastClause.value || props.withoutLast === null) return null
  if (props.withoutLast === 0) return null
  const text = serialiseClause(lastClause.value)
  const noun = props.withoutLast === 1 ? "directive" : "directives"
  return {
    text: `Removing ${text} gives ${props.withoutLast.toLocaleString("en-GB")} ${noun}.`,
    label: `Remove ${text} filter`,
  }
})
</script>

<template>
  <div class="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line-subtle bg-surface px-4 py-10 text-center">
    <Inbox :size="20" :stroke-width="1.6" class="text-fg-3" aria-hidden="true" />

    <template v-if="variant === 'first-run'">
      <p class="text-sm font-medium text-fg-1">No agent directive exists yet</p>
      <p class="font-mono text-xs text-fg-3">0 directives</p>
      <p class="max-w-[52ch] text-xs leading-5 text-fg-3 text-pretty">
        A directive is created with its agent, so an agent without one is expected until a version is published. Check
        Data coverage if you expected directives here.
      </p>
      <div class="mt-2 flex flex-wrap items-center justify-center gap-2">
        <NuxtLink to="/agents" class="ix-button-secondary inline-flex h-8 items-center px-3 text-xs">Open Agents</NuxtLink>
        <NuxtLink to="/coverage" class="ix-button-secondary inline-flex h-8 items-center px-3 text-xs">
          Open Data coverage
        </NuxtLink>
      </div>
    </template>

    <template v-else-if="variant === 'filtered'">
      <p class="text-sm font-medium text-fg-1">No directives match these filters</p>
      <p class="font-mono text-xs text-fg-3">0 directives match</p>
      <ul v-if="tokens.length" class="mt-1 flex flex-wrap items-center justify-center gap-1.5" aria-label="Active filters">
        <li v-for="(token, index) in tokens" :key="`${token.field}-${token.value}-${index}`">
          <IxQueryToken :field="token.field" :value="token.value" :negated="token.negated" />
        </li>
      </ul>
      <p v-if="suggestion" class="max-w-[52ch] text-xs leading-5 text-fg-2">{{ suggestion.text }}</p>
      <div class="mt-2 flex flex-wrap items-center justify-center gap-2">
        <button
          v-if="suggestion"
          type="button"
          class="ix-button-secondary inline-flex h-8 items-center gap-1.5 px-3 text-xs"
          @click="emit('action', 'remove-last')"
        >
          <SlidersHorizontal :size="12" :stroke-width="2" aria-hidden="true" />
          {{ suggestion.label }}
        </button>
        <button type="button" class="ix-button-secondary h-8 px-3 text-xs" @click="emit('action', 'clear')">
          Clear all
        </button>
      </div>
    </template>

    <template v-else>
      <p class="text-sm font-medium text-fg-1">No directives on this page</p>
      <p class="max-w-[52ch] text-xs leading-5 text-fg-3 text-pretty">
        This cursor page is empty, but earlier pages may still hold directives.
      </p>
      <button type="button" class="ix-button-secondary mt-2 h-8 px-3 text-xs" @click="emit('action', 'first-page')">
        First page
      </button>
    </template>
  </div>
</template>
