import { requiredSample } from "./samples.ts";
export const memories = [
  { name: "Deployment runbook", tokens: 384, score: 96 },
  { name: "Last incident summary", tokens: 256, score: 89 },
  { name: "Release checklist", tokens: 160, score: 81 },
  { name: "Team preferences", tokens: 96, score: 62 },
];
// Enumerate the 16 possible packs for this fixed illustration.
const packs = memories
  .reduce((sets, item) => [...sets, ...sets.map((set) => [...set, item])], [
    [],
  ] as (typeof memories)[])
  .map((items) => ({
    items,
    score: items.reduce((n, m) => n + m.score, 0),
    tokens: items.reduce((n, m) => n + m.tokens, 0),
  }))
  .sort((a, b) => b.score - a.score || a.tokens - b.tokens);
export function packForBudget(budget: number) {
  return requiredSample(packs.find((p) => p.tokens <= budget));
}
