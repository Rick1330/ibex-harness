import { requiredSample, ownValue } from "../../shared/samples";
import { related, type Sample } from "./console";

// Illustrative excerpts and retrievals. IDs point to the same records as the lists.
export const sources: Record<string, string> = {
  "8e2c4a1f":
    "If it’s lost, please refund me to my original card, not store credit.",
  "2b70d9e3": "Use my office address from now on. It’s 14 Pine St, Floor 3.",
  a41f77c0:
    "Done. I’ve rerouted it to 14 Pine St, Floor 3. New estimate is Wednesday.",
  f3091b52: "Billing playbook · Chargebacks above $500 require manual review.",
  "7d18c6a9": "The old billing address on my account is 9 Harbor Rd.",
  "03ae8e14":
    "An inferred tone instruction was flagged during extraction. It cannot enter a model request.",
  c91d2b60: "Please email the confirmation instead of calling me.",
  "4be85a07":
    "I need to cancel our Business subscription before the next renewal.",
  e2a40d93: "The blender arrived with a cracked jar on November 12.",
  "5d7b0a2c":
    "Refund policy · Verify the order number before authorizing a refund.",
  b60e93f1: "Use Berlin local time for opening hours at the new store.",
  d4a18e72: "Could you text me when the carrier confirms the new route?",
  "61f9c3b0": "Was the delivery to Norway held up at customs?",
};
type Event = [session: string, turn: number, score: number, packed: boolean];
const events: Record<string, Event[]> = {
  "8e2c4a1f": [
    ["90d4c1b8", 1, 0.82, true],
    ["3a9d54e7", 2, 0.79, true],
    ["41ba97c0", 3, 0.76, true],
  ],
  "2b70d9e3": [
    ["7c3f9e21", 2, 0.91, true],
    ["1b72d0a9", 1, 0.88, true],
    ["7c3f9e21", 1, 0.85, true],
  ],
  a41f77c0: [["1b72d0a9", 2, 0.84, true]],
  f3091b52: [["c58e1f02", 2, 0.66, true]],
  "7d18c6a9": [["7c3f9e21", 2, 0.58, false]],
  "03ae8e14": [["7c3f9e21", 2, 0.41, false]],
  c91d2b60: [
    ["7c3f9e21", 2, 0.77, true],
    ["7c3f9e21", 1, 0.73, true],
  ],
  "4be85a07": [["c58e1f02", 1, 0.63, false]],
  e2a40d93: [["90d4c1b8", 3, 0.79, true]],
  "5d7b0a2c": [
    ["90d4c1b8", 1, 0.9, true],
    ["41ba97c0", 1, 0.78, true],
  ],
  b60e93f1: [["5ae3f8b2", 3, 0.91, true]],
  d4a18e72: [
    ["f60b7a24", 1, 0.76, true],
    ["7c3f9e21", 2, 0.71, true],
  ],
  "61f9c3b0": [["a1c2e8f4", 1, 0.73, true]],
};
export function retrievals(memory: Sample) {
  return (ownValue(events, memory.id) ?? []).map(([id, turn, score, packed]) => ({
    session: requiredSample(related("sessions").find((s) => s.id === id)),
    turn,
    score: score.toFixed(2),
    packed,
  }));
}
export function activity(session: Sample) {
  return related("memories")
    .flatMap((memory) => {
      const source = requiredSample(memory.fields["Extracted from"]);
      const matches = retrievals(memory)
        .filter((e) => e.session === session)
        .map((e) => ({
          memory,
          turn: e.turn,
          action: e.packed ? "Recalled" : "Excluded",
          score: e.score,
        }));
      if (source.includes(session.id))
        matches.push({
          memory,
          turn: Number(source.split("· T")[1]),
          action: "Extracted",
          score: requiredSample(memory.fields.Confidence),
        });
      return matches;
    })
    .sort((a, b) => a.turn - b.turn || Number(b.score) - Number(a.score));
}
