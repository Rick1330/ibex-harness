import { ownValue } from "./samples.ts";
import type { Sample } from "./console.ts";

export const blank = () => ({
  query: "",
  facet: {} as Record<string, string[]>,
  preset: "",
  group: "",
});
type View = ReturnType<typeof blank>;
const errorThreshold = 1;
export const presets: Record<string, Record<string, (r: Sample) => boolean>> = {
  "audit-log": {
    "Needs attention": (r) => r.fields.Outcome !== "applied",
    Denied: (r) => r.fields.Outcome === "rejected",
    "Policy changes": (r) => ownValue(r.fields, "Action")?.includes("policy") ?? false,
  },
  incidents: {
    Open: (r) => r.fields.State !== "resolved",
    Unassigned: (r) => r.fields.Owner === "Unassigned",
  },
  agents: {
    Active: (r) => r.fields.Status === "active",
    Inactive: (r) => r.fields.Status !== "active",
    [`Error rate ≥ ${errorThreshold}%`]: (r) =>
      Number.parseFloat(r.fields["Error rate"] ?? "") >= errorThreshold,
  },
  sessions: {
    Errored: (r) => r.fields.Status === "errored",
    "Slow (>10 s)": (r) => Number.parseFloat(ownValue(r.fields, "Latency") ?? "") > 10,
    "Memory extracted": (r) => /↑[1-9]/.test(r.fields["Recall / writes"] ?? ""),
  },
  memories: {
    "Never retrieved": (r) => r.fields.Retrieved === "0",
    Quarantined: (r) => r.fields.Status === "quarantined",
    "Contains PII": (r) => ownValue(r.fields, "Tags")?.includes("PII") ?? false,
    Superseded: (r) => r.fields.Status === "superseded",
    Imported: (r) => r.fields["Extracted from"] === "import",
  },
  explore: {
    "Partial evidence": (r) => r.fields.Evidence === "partial",
    "Slow (>5 s)": (r) => Number.parseFloat(ownValue(r.fields, "Duration") ?? "") > 5,
  },
};
export function matches(row: Sample, view: View, kind: string) {
  const { query, preset, facet } = view;
  if (preset) {
    const test = ownValue(ownValue(presets, kind) ?? {}, preset);
    if (!test?.(row)) return false;
  }
  const haystack = [row.id, ...Object.values(row.fields)]
    .join(" ")
    .toLowerCase();
  return (
    query
      .trim()
      .toLowerCase()
      .split(/\s+/)
      .every((word) => haystack.includes(word)) &&
    Object.entries(facet).every(
      ([k, v]) => !v.length || v.includes(ownValue(row.fields, k) ?? ""),
    )
  );
}

export function saveView(saved: View[], view: View) {
  const key = JSON.stringify(view);
  if (!saved.some((item) => JSON.stringify(item) === key))
    saved.push(structuredClone(view));
}

export function toggleFacet(facet: View["facet"], key: string, value: string) {
  const picked = ownValue(facet, key) ?? [];
  const next = picked.includes(value)
    ? picked.filter((item) => item !== value)
    : [...picked, value];
  return { ...facet, [key]: next };
}
