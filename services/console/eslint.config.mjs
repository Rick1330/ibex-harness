import withNuxt from "./.nuxt/eslint.config.mjs"

export default withNuxt({
  ignores: [
    ".output/**",
    ".nuxt/**",
    ".nuxt-stale-*/**",
    "test-results/**",
    "playwright-report/**",
    // Generated from services/api/openapi.snapshot.json by
    // `pnpm --filter @ibex/console generate:contracts`; do not hand-edit.
    "shared/operator/generated/**",
  ],
})
