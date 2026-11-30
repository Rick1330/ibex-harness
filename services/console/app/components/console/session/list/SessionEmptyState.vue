<script setup lang="ts">
import { computed } from "vue"
import { Inbox, SlidersHorizontal } from "@lucide/vue"
import IxQueryToken from "@/components/ix/IxQueryToken.vue"
import { serialiseClause, toTokens } from "@/lib/query"
import type { QueryState } from "@/lib/query"

/**
 * The three empty states (board 05).
 *
 * - **first run** — nothing in the window: says which window, and offers the two
 *   next steps that are most likely to help (widen, check Data coverage).
 * - **filters too narrow** — names every active filter, and how many rows the
 *   most recent one is hiding, so the reader can undo one thing instead of all.
 * - **empty cursor page** — earlier pages may still hold sessions.
 *
 * The filtered state's title is "No sessions match these filters": that sentence
 * is asserted by the frozen browser suite, so board 05's "0 sessions match" is
 * carried as the count line under it rather than replacing it.
 */
const props = defineProps<{
  variant: "first-run" | "filtered" | "cursor"
  state: QueryState
  /** Rows that remain if the last clause is removed. */
  withoutLast: number | null
  /** Resolved window, when one is set. */
  rangeWindow: { from: string; to: string } | null
}>()

const emit = defineEmits<{
  action: [kind: "clear" | "widen" | "first-page" | "remove-last"]
}>()

const tokens = computed(() => toTokens(props.state))

const lastClause = computed(() => props.state.clauses[props.state.clauses.length - 1] ?? null)

const suggestion = computed(() => {
  if (!lastClause.value || props.withoutLast === null) return null
  if (props.withoutLast === 0) return null
  const text = serialiseClause(lastClause.value)
  return {
    text: `Removing ${text} gives ${props.withoutLast.toLocaleString("en-US")} ${props.withoutLast === 1 ? "session" : "sessions"}.`,
    label: `Remove ${serialiseClause(lastClause.value)} filter`,
  }
})

const windowText = computed(() => {
  if (!props.rangeWindow) return null
  return `${props.rangeWindow.from} → ${props.rangeWindow.to} UTC`
})
</script>

<template>
  <div class="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line-subtle bg-surface px-4 py-10 text-center">
    <Inbox :size="20" :stroke-width="1.6" class="text-fg-3" aria-hidden="true" />

    <template v-if="variant === 'first-run'">
      <p class="text-sm font-medium text-fg-1">No sessions in this range</p>
      <p class="max-w-[52ch] text-xs leading-5 text-fg-3 text-pretty">
        <template v-if="windowText">Agents have not started a session between {{ windowText }}.</template>
        <template v-else>No session has been recorded for this organization yet.</template>
        Widen the range, or check Data coverage if you expected traffic.
      </p>
      <div class="mt-2 flex flex-wrap items-center justify-center gap-2">
        <button type="button" class="ix-button-secondary h-8 px-3 text-xs" @click="emit('action', 'widen')">
          Last 7 d
        </button>
        <NuxtLink to="/coverage" class="ix-button-secondary inline-flex h-8 items-center px-3 text-xs">
          Open Data coverage
        </NuxtLink>
      </div>
    </template>

    <template v-else-if="variant === 'filtered'">
      <p class="text-sm font-medium text-fg-1">No sessions match these filters</p>
      <p class="font-mono text-xs text-fg-3">0 sessions match</p>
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
          Clear filters
        </button>
      </div>
    </template>

    <template v-else>
      <p class="text-sm font-medium text-fg-1">No sessions on this page</p>
      <p class="max-w-[52ch] text-xs leading-5 text-fg-3 text-pretty">
        This cursor page is empty, but earlier pages may still hold sessions.
      </p>
      <button type="button" class="ix-button-secondary mt-2 h-8 px-3 text-xs" @click="emit('action', 'first-page')">
        First page
      </button>
    </template>
  </div>
</template>
