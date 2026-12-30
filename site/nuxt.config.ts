import { readFileSync } from "node:fs";
import releases from "./app/data/releases.json";
import proxy from "./public/benchmarks/benchmark-data.json";
function requiredInput<T>(value: T | undefined): T {
  if (value === undefined) throw new Error("Missing release, benchmark or quickstart example");
  return value;
}
const release = requiredInput(releases.at(0));
const { short_sha, run_url, timestamp, profile, k6 } = requiredInput(
  proxy.runs.at(0),
);
const source = requiredInput(
  readFileSync("./content/docs/01.getting-started/03.quickstart.md", "utf8")
    .split("## 4. Send a chat completion")
    .at(1),
);
const examples = Object.fromEntries(
  ["curl", "Node.js", "Python"].map((name) => {
    const block = requiredInput(source.split('label="' + name + '"').at(1));
    const code = requiredInput(block.split("```").at(1))
      .split("\n")
      .slice(1)
      .join("\n")
      .trim();
    return [name, name === "curl" ? code.slice(code.indexOf("curl ")) : code];
  }),
);
export default defineNuxtConfig({
  css: ["~/assets/site.css"],
  appConfig: {
    showcase: {
      examples,
      release: { version: release.version, date: release.date },
      benchmark: { short_sha, run_url, timestamp, profile, k6 },
    },
  },
  extends: ["docus"],
  colorMode: { storage: "sessionStorage", storageKey: "site-display-session" },
  modules: ["@nuxt/eslint"],
  compatibilityDate: "2026-10-20",
  devtools: { enabled: false },
  site: {
    name: "IBEX Harness",
    url: "https://ibexharness.com",
    description:
      "Memory and context infrastructure for agents that have to work in the real world.",
  },
  content: {
    experimental: { sqliteConnector: "native" },
    build: {
      markdown: {
        highlight: {
          theme: { default: "vitesse-light", dark: "vitesse-dark" },
          langs: [
            "bash",
            "diff",
            "json",
            "js",
            "ts",
            "html",
            "css",
            "vue",
            "shell",
            "mdc",
            "md",
            "yaml",
            "go",
            "python",
            "sql",
            "toml",
          ],
        },
      },
    },
  },
  mdc: {
    highlight: { shikiEngine: "javascript" },
  },
  llms: {
    domain: "https://ibexharness.com",
    title: "IBEX Harness",
    description:
      "Agent memory and context infrastructure with explicit evidence and honest status.",
    full: {
      title: "IBEX Harness documentation",
      description: "The complete public documentation for IBEX Harness.",
    },
  },
  ogImage: { zeroRuntime: true },
  robots: {
    sitemap: "/sitemap.xml",
  },
  nitro: {
    externals: {
      inline: ["@iconify/utils"],
    },
    prerender: {
      // Bound parallel social-card renders on memory-constrained builders.
      concurrency: 3,
      routes: [
        "/fixtures/snapshot.json",
        "/product",
        "/product/console",
        "/community",
        "/demo",
        "/sitemap.xml",
        "/robots.txt",
      ],
    },
  },
  sitemap: {
    excludeAppSources: true,
    sources: ["/api/__sitemap__/blog"],
    urls: [
      "/",
      "/product",
      "/product/console",
      "/community",
      "/benchmarks",
      "/releases",
      "/blog",
    ],
  },
  app: {
    head: {
      htmlAttrs: { lang: "en" },
      link: [
        {
          rel: "icon",
          type: "image/png",
          href: "/brand/android-chrome-192x192.png",
        },
        { rel: "apple-touch-icon", href: "/brand/android-chrome-192x192.png" },
        { rel: "manifest", href: "/site.webmanifest" },
      ],
    },
  },
});
