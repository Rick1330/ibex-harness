<script setup lang="ts">
import { ownValue } from "../../shared/samples";
import { computed, ref } from "#imports";
const { page } = defineProps<{ page: string }>();
const stages: Record<string, string[][]> = {
  "login-states": [
    [
      "Empty submission",
      "Enter a personal access token. The browser checks for an empty field before sending anything.",
    ],
    [
      "Signing in",
      "The field stays disabled while the request is in progress.",
    ],
    [
      "Token rejected",
      "That personal access token was not accepted. Check the token or request a new one.",
    ],
    [
      "Rate limited · 429",
      "Too many sign-in attempts. Wait a moment and try again.",
    ],
    [
      "Unavailable · 503",
      "The authentication service is unavailable. No session has been created.",
    ],
  ],
  "session-lifecycle": [
    [
      "Sign in",
      "The operator submits a personal access token once to the same-origin Console.",
    ],
    [
      "Start a session",
      "The Console relays the session cookies and discards the token.",
    ],
    [
      "Read a record",
      "The Console forwards the access cookie for this request. Responses are never cached.",
    ],
    [
      "Access expires",
      "The Console attempts to refresh the session and retries the read once.",
    ],
    [
      "Refresh token reused",
      "The session family is revoked. The next read requires sign-in.",
    ],
    [
      "Sign out",
      "The Console clears cookies even when the upstream API is unavailable.",
    ],
  ],
  "auth-in-console": [
    [
      "Signed out · 401",
      "Sign in again to read sessions. Previously displayed session data is cleared.",
    ],
    [
      "Permission denied · 403",
      "The current account lacks the required grant. Ask an organization administrator for access.",
    ],
  ],
};
const selected = ref(0);
const items = computed(() => ownValue(stages, page) ?? []);
</script>
<template>
  <p>Sign-in illustration · Credentials are disabled in this demo.</p>
  <article v-if="page === 'login'" class="sign-in">
    <i class="mark" />
    <h2>Sign in to IBEX Console</h2>
    <p>Operator workspace</p>
    <b>Personal access token</b>
    <div class="card">••••••••••••••••</div>
    <p>The Console exchanges the token for a session cookie.</p>
    <button disabled>Sign in</button>
  </article>
  <div v-else class="split">
    <div class="stack">
      <button
        v-for="(item, i) in items"
        :key="item[0]"
        class="turn"
        :class="{ chosen: i === selected }"
        @focus="selected = i"
        @mouseenter="selected = i"
        @click="selected = i"
      >
        {{ i + 1 }} · {{ item[0] }}
      </button>
    </div>
    <article class="inspector">
      <small>Operator session</small>
      <h2>{{ items[selected]?.[0] }}</h2>
      <p>{{ items[selected]?.[1] }}</p>
    </article>
  </div>
</template>
<style scoped>
.sign-in {
  margin: 4vh auto;
  max-width: 420px;
  text-align: center;
  padding: 32px;
}
.mark {
  display: block;
  margin: 0 auto 16px;
  background: var(--mark) center/contain no-repeat;
  width: 48px;
  height: 48px;
}
.sign-in .card {
  margin: 12px 0;
  color: var(--sub);
  letter-spacing: 0.15em;
}
.sign-in button {
  cursor: default;
  background: var(--ix-raised);
  width: 100%;
}
</style>
