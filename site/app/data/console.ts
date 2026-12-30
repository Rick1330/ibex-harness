import { requiredSample, ownValue } from "./samples.ts";
import groups from "./groups.json" with { type: "json" };
export type Sample = { id: string; fields: Record<string, string> };
export const tables: Record<
  string,
  { description: string; metrics?: string[][]; rows: Sample[] }
> = {};
export const navigation = groups.slice(0, -1);
export const auth = requiredSample(groups.at(-1)).items.map((item) => item.key);
export const tabs: Record<string, string[]> = {
  agents: [
    "agent-detail",
    "agent-sessions",
    "agent-memories",
    "agent-directive",
    "agent-config",
  ],
  sessions: [
    "session-conversation",
    "session-timeline",
    "session-memories",
    "session-evidence",
    "session-raw",
  ],
  memories: [
    "memory-detail",
    "memory-retrievals",
    "memory-lineage",
    "memory-evidence",
  ],
  directives: ["directive-detail"],
  explore: ["run-detail"],
};
const names: Record<string, string> = {
  "agent-detail": "Behavior",
  "agent-config": "Configuration",
  "memory-detail": "Summary",
  "mcp-tools": "MCP tools",
  coverage: "Data coverage",
  "auth-in-console": "Auth in Console",
};
export function label(key: string) {
  const text = key
    .replace(/^(agent|memory|session(?!-lifecycle))-/, "")
    .replaceAll("-", " ");
  return ownValue(names, key) || text.charAt(0).toUpperCase() + text.slice(1);
}
export function title(row: Sample) {
  return Object.values(row.fields)[0] || row.id;
}
export function related(key: string, agent?: string) {
  return (ownValue(tables, key)?.rows || []).filter(
    (row) => !agent || row.fields.Agent === agent,
  );
}
export function link(key: string, row: Sample, origin = "") {
  const page = ownValue(tabs, key)?.at(0) || key;
  return "#" + page + "/" + row.id + (origin ? "/" + origin : "");
}
