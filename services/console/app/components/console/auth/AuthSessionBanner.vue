<script setup lang="ts">
import { computed } from "vue"
import { Clock3, TriangleAlert } from "@lucide/vue"
import {
  SESSION_ENDED_COPY,
  SESSION_EXPIRY_NOT_EXPOSED,
  sessionExpiresLabel,
} from "@/lib/login-view"

/**
 * In-console session lifecycle banner (board 10).
 *
 * Two states:
 * - `expiring` shows the remaining minutes only when a caller supplies them.
 *   No served contract reports cookie expiry or the rotation window today, so
 *   the honest default is `IxNotExposed` — a countdown is never estimated.
 * - `ended` is static copy from the board and offers the one remedy that works:
 *   a same-origin sign-in link that returns here afterwards.
 *
 * `provisional` labels the rotation window exactly as the board does, so a
 * future contract cannot silently become a promise before RS256 cutover.
 */
const props = withDefaults(
  defineProps<{
    state: "expiring" | "ended"
    minutesRemaining?: number | null
    provisional?: boolean
  }>(),
  { minutesRemaining: null, provisional: false },
)

const minutes = computed(() => {
  const value = props.minutesRemaining
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return null
  return Math.floor(value)
})

const expiryLabel = computed(() =>
  minutes.value === null ? null : sessionExpiresLabel(minutes.value),
)
</script>

<template>
  <section v-if="state === 'ended'" class="ix-auth-banner" data-tone="crit" role="status">
    <TriangleAlert class="ix-auth-banner-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
    <div class="ix-auth-banner-copy">
      <p class="ix-auth-banner-title">{{ SESSION_ENDED_COPY.title }}</p>
      <p class="ix-auth-banner-body">{{ SESSION_ENDED_COPY.body }}</p>
    </div>
    <SessionSignInLink class="ix-auth-banner-action" />
  </section>

  <IxNotExposed
    v-else-if="expiryLabel === null"
    label="Session expiry"
    :reason="SESSION_EXPIRY_NOT_EXPOSED.reason"
    :source="SESSION_EXPIRY_NOT_EXPOSED.source"
  />

  <section v-else class="ix-auth-banner" data-tone="neutral" role="status">
    <Clock3 class="ix-auth-banner-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
    <div class="ix-auth-banner-copy">
      <p class="ix-auth-banner-title">{{ expiryLabel }}</p>
      <p v-if="provisional" class="ix-auth-banner-provisional">
        <span class="ix-auth-banner-chip">provisional</span>
        <span>until RS256 cutover</span>
      </p>
    </div>
  </section>
</template>

<style scoped>
.ix-auth-banner {
  --auth-tone: var(--ix-line);
  --auth-icon: var(--ix-fg-3);
  --auth-tint: var(--ix-surface);
  display: flex;
  align-items: flex-start;
  gap: 0.75rem;
  border: 1px solid var(--auth-tone);
  border-radius: 10px;
  padding: 0.875rem 1rem;
  background: var(--auth-tint);
}

.ix-auth-banner[data-tone="crit"] {
  --auth-tone: var(--ix-crit);
  --auth-icon: var(--ix-crit);
  --auth-tint: var(--ix-crit-tint);
}

.ix-auth-banner-icon {
  flex: none;
  margin-top: 0.125rem;
  color: var(--auth-icon);
}

.ix-auth-banner-copy {
  display: flex;
  min-width: 0;
  flex: 1 1 0;
  flex-direction: column;
  gap: 0.25rem;
}

.ix-auth-banner-title {
  font-size: 0.875rem;
  line-height: 1.25rem;
  font-weight: 500;
  color: var(--ix-fg-1);
}

.ix-auth-banner-body {
  font-size: 0.8125rem;
  line-height: 1.25rem;
  color: var(--ix-fg-2);
}

.ix-auth-banner-provisional {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.8125rem;
  color: var(--ix-fg-2);
}

.ix-auth-banner-chip {
  display: inline-flex;
  height: 1.25rem;
  align-items: center;
  border: 1px solid var(--ix-line);
  border-radius: 5px;
  padding: 0 0.4375rem;
  background: var(--ix-raised);
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  color: var(--ix-fg-2);
}

.ix-auth-banner-action {
  flex: none;
  align-self: center;
}

@media (max-width: 640px) {
  .ix-auth-banner {
    flex-wrap: wrap;
  }

  .ix-auth-banner-action {
    margin-left: 1.875rem;
  }
}
</style>
