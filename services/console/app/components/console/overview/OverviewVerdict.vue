<script setup lang="ts">
import { computed } from "vue"
import { CircleCheck, CircleDashed, CircleX, TriangleAlert } from "@lucide/vue"
import SessionSignInLink from "@/components/console/SessionSignInLink.vue"

/**
 * The Overview verdict band (board 11, `.vd`).
 *
 * The board draws one 12/16 band with a 3px left edge in the tone colour, a
 * 22px glyph, a 15/600 title, a 13.5 body and the contract line at the right.
 * It carries no eyebrow and no second paragraph: the finding list below owns
 * the detail, so the band states one sentence and the reason it is not stronger.
 */
const props = withDefaults(
  defineProps<{
    tone: "healthy" | "attention" | "unknown" | "down" | "unavailable"
    title: string
    body?: string
    /** The contracts behind the sentence, printed in mono at the right. */
    meta?: string
    /** Render the sign-in remedy a session refusal names. */
    signIn?: boolean
  }>(),
  { body: undefined, meta: undefined, signIn: false },
)

const icon = computed(() => {
  if (props.tone === "healthy") return CircleCheck
  if (props.tone === "attention") return TriangleAlert
  if (props.tone === "down" || props.tone === "unavailable") return CircleX
  return CircleDashed
})
</script>

<template>
  <section class="overview-verdict" :data-tone="tone" aria-live="polite">
    <span class="overview-verdict-icon" aria-hidden="true">
      <component :is="icon" :size="22" :stroke-width="1.75" />
    </span>
    <div class="min-w-0 flex-1">
      <h2 class="overview-verdict-title">{{ title }}</h2>
      <p v-if="body" class="overview-verdict-body">{{ body }}</p>
    </div>
    <div class="overview-verdict-meta">
      <span v-if="meta" class="overview-verdict-src">{{ meta }}</span>
      <SessionSignInLink v-if="signIn" />
    </div>
  </section>
</template>

<style scoped>
.overview-verdict {
  --verdict-tone: var(--ix-fg-3);
  display: flex;
  flex: none;
  align-items: center;
  gap: 0.875rem;
  border: 1px solid var(--ix-line);
  border-left: 3px solid var(--verdict-tone);
  border-radius: 10px;
  background: color-mix(in srgb, var(--verdict-tone) 6%, var(--ix-surface));
  padding: 0.75rem 1rem;
}

.overview-verdict[data-tone="healthy"] {
  --verdict-tone: var(--ix-ok);
  background: var(--ix-ok-tint);
}

.overview-verdict[data-tone="attention"] {
  --verdict-tone: var(--ix-warn);
  background: var(--ix-warn-tint);
}

.overview-verdict[data-tone="down"],
.overview-verdict[data-tone="unavailable"] {
  --verdict-tone: var(--ix-crit);
  background: var(--ix-crit-tint);
}

.overview-verdict-icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  color: var(--verdict-tone);
}

.overview-verdict-title {
  font-size: 0.9375rem;
  line-height: 1.25rem;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--ix-fg-1);
}

.overview-verdict-body {
  margin-top: 0.125rem;
  font-size: 0.84375rem;
  line-height: 1.3125rem;
  color: var(--ix-fg-2);
}

.overview-verdict-meta {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 0.5rem;
}

.overview-verdict-src {
  font-family: var(--font-mono);
  font-size: 0.75rem;
  /* fg-off on the warn tint does not reach 4.5:1; fg-2 does at every tone. */
  color: var(--ix-fg-2);
}

@media (max-width: 767px) {
  .overview-verdict {
    align-items: flex-start;
  }

  .overview-verdict-meta {
    display: none;
  }
}
</style>
