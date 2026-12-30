export const repo = "https://github.com/Rick1330/ibex-harness";
export const docs = "/docs";
export const quick = docs + "/getting-started/quickstart";
export const statusPage = docs + "/architecture/status-and-evidence";
export const releasePage = "/releases";
export const benchmarkPage = "/benchmarks";
export const socials = {
  GitHub: repo,
  Discord: "https://discord.gg/8QvTW4aQGk",
  LinkedIn: "https://www.linkedin.com/company/147065332/",
  X: "https://x.com/ibexharness",
};
export const product = {
  "Request lifecycle": "/product",
  "Console guide": "/product/console",
  Benchmarks: benchmarkPage,
  "Status & evidence": statusPage,
};
export const sections = {
  Product: { ...product, "Console demo": "/demo/#overview" },
  Build: {
    Documentation: docs,
    Quickstart: quick,
    "Request architecture": docs + "/architecture/request-lifecycle",
    "Engineering blog": "/blog",
  },
  Project: {
    Releases: releasePage,
    Community: "/community",
    "Source code": repo,
    "Report a bug": repo + "/issues",
  },
  Trust: {
    "Report a vulnerability": repo + "/security/advisories/new",
    "Security policy": repo + "/security/policy",
    "Apache-2.0 license": repo + "/blob/main/LICENSE",
    Notices: repo + "/blob/main/NOTICE",
  },
};
export const destinations = [
  ...Object.values(sections),
  socials,
  {
    "Run it locally · Quickstart": "/#quickstart",
    "Context simulator": "/#context",
    "Console tour": "/#tour",
  },
].flatMap((group) =>
  Object.entries(group).map(([name, href]) => ({ name, href })),
);
