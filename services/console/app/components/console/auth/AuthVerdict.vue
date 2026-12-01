<script setup lang="ts">
import { computed } from "vue"
import { LockKeyhole, ShieldAlert } from "@lucide/vue"
import { authVerdictView, type AuthVerdictStatus } from "@/lib/login-view"
import { loginHref } from "@/lib/navigation"

/**
 * The shared in-console auth refusal (board 10).
 *
 * 401 and 403 are different problems with different remedies, and the board
 * makes that visible: a 401 is a missing session, so signing in is the action;
 * a 403 is a signed-in session without the grant, so signing in again cannot
 * help and the reader is pointed at an admin-issued token instead.
 *
 * The component renders copy from one pure view module, so a second page cannot
 * re-word the same refusal. It owns no fetch and no redirect.
 */
const props = withDefaults(
  defineProps<{
    status: AuthVerdictStatus
    /** What the read is for, e.g. `sessions` or `evidence`. */
    resource: string
    /** The contract path the refusal came from. */
    contract: string
    /**
     * The page's own sentence, when that page's copy is already frozen and the
     * board's default would change it. The verdict itself stays shared.
     */
    title?: string
    body?: string
    /** Replaces the `<contract> · <status>` line, e.g. to keep a request id. */
    meta?: string
  }>(),
  { title: undefined, body: undefined, meta: undefined },
)

const route = useRoute()
const view = computed(() =>
  authVerdictView({
    status: props.status,
    resource: props.resource,
    contract: props.contract,
    title: props.title,
    body: props.body,
  }),
)
const icon = computed(() => (props.status === 401 ? LockKeyhole : ShieldAlert))
const anotherTokenHref = computed(() => loginHref(route.fullPath))
</script>

<template>
  <section class="ix-auth-verdict" :data-tone="view.tone" role="group" :aria-label="view.title">
    <span class="ix-auth-verdict-icon" aria-hidden="true">
      <component :is="icon" :size="22" :stroke-width="1.75" />
    </span>
    <div class="ix-auth-verdict-copy">
      <h2 class="ix-auth-verdict-title">{{ view.title }}</h2>
      <p class="ix-auth-verdict-body">{{ view.body }}</p>
      <p class="ix-auth-verdict-source">{{ props.meta ?? view.source }}</p>
    </div>
    <div class="ix-auth-verdict-action">
      <SessionSignInLink v-if="view.action === 'sign-in'" />
      <NuxtLink v-else :to="anotherTokenHref" class="ix-button-secondary">
        Use another token
      </NuxtLink>
      <slot name="actions" />
    </div>
  </section>
</template>

<style scoped>
.ix-auth-verdict {
  --auth-tone: var(--ix-fg-3);
  --auth-tint: var(--ix-raised);
  display: flex;
  align-items: flex-start;
  gap: 1rem;
  border: 1px solid var(--auth-tone);
  border-radius: 10px;
  padding: 1rem 1.125rem;
  background: var(--auth-tint);
}

.ix-auth-verdict[data-tone="warn"] {
  --auth-tone: var(--ix-warn);
  --auth-tint: var(--ix-warn-tint);
}

.ix-auth-verdict[data-tone="crit"] {
  --auth-tone: var(--ix-crit);
  --auth-tint: var(--ix-crit-tint);
}

.ix-auth-verdict-icon {
  display: inline-flex;
  flex: none;
  color: var(--auth-tone);
}

.ix-auth-verdict-copy {
  display: flex;
  min-width: 0;
  flex: 1 1 0;
  flex-direction: column;
  gap: 0.25rem;
}

.ix-auth-verdict-title {
  font-size: 0.9375rem;
  line-height: 1.25rem;
  font-weight: 500;
  color: var(--ix-fg-1);
}

.ix-auth-verdict-body {
  font-size: 0.84375rem;
  line-height: 1.25rem;
  color: var(--ix-fg-2);
}

.ix-auth-verdict-source {
  margin-top: 0.25rem;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: var(--ix-fg-3);
}

.ix-auth-verdict-action {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  align-self: center;
  gap: 0.5rem;
}

@media (max-width: 640px) {
  .ix-auth-verdict {
    flex-wrap: wrap;
  }

  .ix-auth-verdict-action {
    margin-left: 2.375rem;
  }
}
</style>
