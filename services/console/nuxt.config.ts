import tailwindcss from "@tailwindcss/vite"

export default defineNuxtConfig({
  compatibilityDate: "2026-10-20",
  devtools: { enabled: false },
  // Nuxt 4.6's `#syncAllowedHosts` calls `.toLowerCase()` on the dev hostname;
  // leaving it unset resolves to the template and crashes `nuxt dev`. Default
  // to loopback explicitly; NUXT_HOST/HOST still override.
  devServer: {
    host: process.env.NUXT_HOST || process.env.HOST || "127.0.0.1",
  },
  ssr: true,
  modules: ["shadcn-nuxt", "@nuxt/eslint", "@nuxtjs/color-mode"],
  vite: {
    plugins: [tailwindcss()],
  },
  css: ["~/assets/css/main.css"],
  components: [{ path: "~/components", pathPrefix: false }],
  colorMode: {
    classSuffix: "",
    // v2 is dark-first (spec §2, plan D8): dark unless the operator chose
    // otherwise. `system` stays available from the three-way toggle.
    preference: "dark",
    fallback: "dark",
    storageKey: "ibex-console-theme",
  },
  shadcn: {
    prefix: "",
    componentDir: "~/components/ui",
  },
  runtimeConfig: {
    operatorApiOrigin: "",
    // Server-only readiness probe target. Never copied into `public`, never
    // returned in a response. Empty keeps `/ready` at "console is serving".
    operatorApiInternalOrigin: "",
    operatorSessionCookieName: "ibex_session",
    consoleReadOnly: "1",
    public: {
      ibexEnv: "local",
    },
  },
  nitro: {
    preset: "node-server",
  },
  app: {
    head: {
      htmlAttrs: { lang: "en" },
      title: "IBEX Console",
      meta: [
        {
          name: "description",
          content:
            "IBEX operator console for evidence-backed sessions, traces, memories, directives, and platform health.",
        },
        { name: "theme-color", content: "#f8f7f2", media: "(prefers-color-scheme: light)" },
        { name: "theme-color", content: "#131615", media: "(prefers-color-scheme: dark)" },
        { name: "color-scheme", content: "light dark" },
      ],
    },
  },
  typescript: {
    strict: true,
  },
  eslint: {
    config: {
      stylistic: false,
    },
  },
})
