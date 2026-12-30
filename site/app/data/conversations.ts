import { requiredSample, ownValue } from "./samples.ts";
import { title, type Sample } from "./console.ts";

// Each exchange supplies the next user message and the preceding reply.
// The list fixture owns the opening message and final outcome.
type Exchange = [next: string, reply: string];
const conversations: Record<string, Exchange[]> = {
  "1b72d0a9": [
    [
      "Could you text me when the carrier confirms the new route?",
      "I have the office on Pine Street. Shall I request a carrier update?",
    ],
  ],
  "5e1a7c39": [
    [
      "The old billing address on my account is 9 Harbor Rd.",
      "I’ll check the cart and promotion details.",
    ],
    [
      "The subtotal is $85. Only the desk lamp is on sale.",
      "What’s the subtotal, and are any items on sale?",
    ],
    [
      "Try applying the code without the lamp.",
      "The lamp is excluded from this offer.",
    ],
    ["Did it go through?", "(model timed out)"],
    [
      "Can you retry the calculation?",
      "I couldn’t confirm the discount. I can try again.",
    ],
  ],
  "90d4c1b8": [
    [
      "The blender arrived with a cracked jar on November 12.",
      "I found order #47790. What arrived damaged?",
    ],
    [
      "Yes, refund the original card.",
      "I can return the payment to your original card. Proceed?",
    ],
  ],
  d02a6c58: [
    [
      "Yes, end it at the end of this billing cycle.",
      "Your Business plan renews on 1 Dec. Shall I stop the renewal?",
    ],
  ],
  "5ae3f8b2": [
    [
      "Use Berlin local time for opening hours at the new store.",
      "Which time zone should Store 2 use?",
    ],
    ["We open at nine on weekdays.", "What are the opening hours?"],
    ["Add inventory and shipping.", "Which setup tasks should I include?"],
    [
      "Yes, save that.",
      "I’ve included inventory sync and shipping zones. Ready to save?",
    ],
  ],
  a1c2e8f4: [
    ["Oslo, Norway.", "Which city should I check for delivery coverage?"],
  ],
  f60b7a24: [
    ["It’s the parcel ending in 081.", "Which parcel should I track?"],
    [
      "Was the delivery to Norway held up at customs?",
      "I found the latest scan at the Oslo sorting center.",
    ],
  ],
  e07b3c15: [
    [
      "The adjustable model, in black.",
      "Is this the adjustable Aria or the fixed-base model?",
    ],
  ],
  "3a9d54e7": [
    ["The left ear stopped working.", "What happened to the headphones?"],
    ["I bought them in March.", "When did you purchase them?"],
    [
      "Yes, start a claim.",
      "They’re inside the warranty period. Open a claim?",
    ],
  ],
  c58e1f02: [
    ["One says pending.", "Are both charges marked as settled?"],
    ["So I only paid once?", "I see one settled payment and an authorization."],
  ],
  b3158f6c: [
    [
      "Use my office address from now on. It’s 14 Pine St, Floor 3.",
      "The order hasn’t shipped yet. What address should I use?",
    ],
    [
      "Please email the confirmation instead of calling me.",
      "I can update the delivery and send confirmation.",
    ],
  ],
  "88d0e4a2": [
    [
      "The workspace invoice.",
      "Is this a workspace invoice or an individual receipt?",
    ],
    [
      "Which tab contains the PDF?",
      "Open the workspace settings and choose Billing.",
    ],
  ],
  "41ba97c0": [
    ["Order 47761.", "What’s the order number?"],
    ["The navy jacket, size M.", "Which item should I mark for return?"],
    ["A refund, please.", "Would you prefer a refund or exchange?"],
    [
      "Yes, generate the label.",
      "The jacket is eligible for a prepaid return. Continue?",
    ],
  ],
};
// Tool calls belong to specific turns, including the final confirmation.
const calls: Record<string, Record<string, string>> = {
  "1b72d0a9": { 2: "reroute_parcel" },
  "5e1a7c39": { 1: "lookup_cart", 4: "Model timeout" },
  "90d4c1b8": { 1: "lookup_order", 3: "issue_refund" },
  d02a6c58: { 1: "lookup_plan", 2: "cancel_plan" },
  "5ae3f8b2": { 5: "create_checklist" },
  f60b7a24: { 2: "track_parcel" },
  e07b3c15: { 2: "search_catalog" },
  "3a9d54e7": { 3: "lookup_order", 4: "open_claim" },
  c58e1f02: { 2: "lookup_charges" },
  b3158f6c: { 1: "lookup_order", 3: "update_address" },
  "41ba97c0": { 5: "issue_label" },
};
export function exchanges(row: Sample) {
  const tools = ownValue(calls, row.id) ?? {};
  const messages = ownValue(conversations, row.id) ?? [];
  return Array.from({ length: messages.length + 1 }, (_, i) => [
    i ? requiredSample(messages.at(i - 1))[0] : title(row),
    messages.at(i)?.[1] ?? requiredSample(row.fields["Last event"]),
    ownValue(tools, String(i + 1)) ?? "none",
    "",
    "",
  ]);
}
