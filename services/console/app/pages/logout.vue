<script setup lang="ts">
import { onMounted, ref } from "vue"
import { useRoute, useRouter } from "vue-router"
import {
  LOGIN_FOOTER_LEFT,
  LOGIN_FOOTER_RIGHT,
  LOGOUT_COPY,
  LOGOUT_PREVIEW_META,
  parseLogoutPreviewState,
} from "@/lib/login-view"
import { footerNavigation } from "@/lib/navigation"

/**
 * Sign-out confirmation (boards 09/10), outside the console shell.
 *
 * The sequence is unchanged from the security-reviewed flow: read this
 * browser's double-submit token from the bootstrap route, ask the BFF to revoke
 * the session family, then land on `/login`. The BFF appends unconditional
 * cookie deletions before the upstream call, so an unreachable API still signs
 * this browser out — that is what the copy promises.
 *
 * `?state=` is a development-only visual preview. It still runs the real
 * revocation and only suppresses the redirect, so a reviewer can see the state
 * without the preview ever leaving a live session behind while claiming it was
 * ended. Production rejects the parameter.
 */
definePageMeta({ layout: false })
useHead({ title: "Signing out · IBEX Console" })

type SessionBootstrap = {
  csrf_cookie_name?: string
  csrf_token?: string | null
}

const route = useRoute()
const router = useRouter()

const preview = parseLogoutPreviewState(route.query.state, import.meta.dev)
const phase = ref<"signing-out" | "signed-out">(preview ?? "signing-out")
const previewMeta = preview ? LOGOUT_PREVIEW_META[preview] : null

onMounted(async () => {
  const headers: Record<string, string> = {}
  try {
    // The CSRF cookie name is deployment-configurable, so the BFF resolves the
    // double-submit token from this browser's own cookie. The page never
    // assumes a cookie name.
    const bootstrap = await $fetch<SessionBootstrap>("/api/operator/session/bootstrap")
    if (bootstrap?.csrf_token) headers["X-CSRF-Token"] = bootstrap.csrf_token
  } catch {
    // Without the token the API rejects the revocation before its handler runs.
    // The BFF's unconditional deletions still clear this browser's cookies, so
    // an unreachable bootstrap must not strand the operator on a protected page.
  }

  try {
    // The API revokes the session family and clears the cookies. The BFF relays
    // the deletions before reporting status, so an invalid session still signs
    // the browser out.
    await $fetch("/api/operator/session/logout", { method: "POST", headers })
  } catch {
    // Revocation can fail when the API is unreachable, but the browser must not
    // stay on a protected page; the login page can replace any stale session.
  }
  // A preview keeps its pinned visual; the revocation above still ran.
  if (preview === "signing-out") return
  phase.value = "signed-out"
  if (preview) return
  await router.replace("/login")
})
</script>

<template>
  <div class="flex min-h-svh flex-col bg-canvas">
    <header class="flex h-14 flex-none items-center justify-between px-4 sm:px-7">
      <span class="flex items-center gap-2 font-mono text-[11.5px] tracking-[0.06em] text-fg-3">
        <IxDot tone="ok" />
        LOCAL · READ-ONLY
      </span>
      <nav class="flex items-center gap-4 text-[13px] text-fg-3" aria-label="Support">
        <a
          v-for="item in footerNavigation"
          :key="item.href"
          :href="item.href"
          target="_blank"
          rel="noreferrer"
          class="hover:text-fg-1"
        >
          {{ item.label }}
        </a>
      </nav>
    </header>

    <main class="flex flex-1 flex-col items-center justify-center px-4 py-10">
      <div v-if="previewMeta" class="mb-4 w-full max-w-[420px]">
        <div class="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span class="text-[13px] font-medium text-fg-1">{{ previewMeta.label }}</span>
          <span class="text-[12px] text-fg-3">{{ previewMeta.note }}</span>
        </div>
        <div class="mt-1 font-mono text-[10.5px] uppercase tracking-[0.06em] text-fg-3">
          State preview · revocation still runs · ?state={{ preview }}
        </div>
      </div>

      <section class="ix-logout-card" aria-live="polite">
        <h1 class="text-[15px] leading-5 font-medium text-fg-1">
          {{ phase === "signing-out" ? LOGOUT_COPY.signingOut : LOGOUT_COPY.signedOut }}
        </h1>
        <p
          v-if="phase === 'signing-out'"
          class="mt-2 max-w-sm text-[13px] leading-[19px] text-fg-2"
        >
          {{ LOGOUT_COPY.body }}
        </p>
        <NuxtLink
          v-else
          to="/login"
          class="ix-button-secondary mt-3 inline-flex"
        >
          {{ LOGOUT_COPY.returnToSignIn }}
        </NuxtLink>
      </section>
    </main>

    <footer
      class="flex h-9 flex-none items-center justify-between gap-4 border-t border-line-subtle px-4 font-mono text-[11.5px] tracking-[0.06em] text-fg-3 sm:px-7"
    >
      <span>{{ LOGIN_FOOTER_LEFT }}</span>
      <span class="hidden sm:inline">{{ LOGIN_FOOTER_RIGHT }}</span>
    </footer>
  </div>
</template>

<style scoped>
.ix-logout-card {
  width: 100%;
  max-width: 420px;
  border: 1px solid var(--ix-line);
  border-radius: 14px;
  padding: 1.75rem;
  background: var(--ix-surface);
  text-align: center;
}
</style>
