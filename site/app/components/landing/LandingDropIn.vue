<template>
  <section id="drop-in" class="feature" aria-labelledby="client-title">
    <div>
      <small>Client configuration</small>
      <h2 id="client-title">Connect your chat client.</h2>
      <p>Send the same messages to the local proxy at <code>localhost:8080/v1</code>. Two headers tell IBEX whose context to retrieve.</p>
      <dl>
        <dt>Authorization</dt>
        <dd>Use the bearer token from local setup.</dd>
        <dt>X-IBEX-Agent-ID</dt>
        <dd>Provide the agent UUID associated with that tenant.</dd>
      </dl>
      <NuxtLink to="/docs/proxy/authentication">See authentication requirements →</NuxtLink>
    </div>
    <div class="client"><LandingCodeTabs /></div>
  </section>
</template>
<style scoped>
.client { min-width: 0 }
dl { margin: 24px 0; border-top: 1px solid var(--line) }
dt { margin-top: 16px; font: 14px monospace }
dd { margin: 4px 0 0; color: var(--muted) }
</style>
