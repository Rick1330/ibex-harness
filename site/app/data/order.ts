export function orderTurns(opening: string) {
  return [
    [
      opening,
      "Order #48213 left Hamburg on Thursday and is currently in Leipzig. It is running about two days late.",
      "lookup_order",
      "1.1 s",
      "2",
    ],
    [
      "Can you send it to my office instead? Same address as last time.",
      "Done. I’ve rerouted it to 14 Pine St, Floor 3. New estimate is Wednesday.",
      "reroute_parcel",
      "1.3 s",
      "3",
    ],
    [
      "Thanks. If it’s lost, please refund me to my original card, not store credit.",
      "Understood. I’ll note that you prefer refunds to your original payment method.",
      "Memory written · 8e2c4a1f",
      "1.4 s",
      "4",
    ],
    ["Great, that’s all.", "", "Capture complete", "1.1 s", "3"],
  ];
}
const lookupMs = 212;
export const timings = [
  {
    time: "11:46:02",
    query: 38,
    packed: 1684,
    input: "9,412",
    output: "2,204",
    operation: `lookup_order (48213) → in_transit · Leipzig · ${lookupMs} ms`,
  },
  {
    time: "11:46:09",
    query: 41,
    packed: 2310,
    input: "9,840",
    output: "2,371",
    operation: "reroute_parcel (48213, 14 Pine St) → confirmed · Wednesday",
  },
  {
    time: "11:46:17",
    query: 61,
    packed: 3096,
    input: "10,218",
    output: "2,486",
    operation: "Memory written · Refund preference · 11:46:19",
  },
  {
    time: "11:46:24",
    query: 44,
    packed: 2544,
    input: "10,466",
    output: "2,364",
    operation: "Evidence complete · fence 6 · 4 of 4 turns captured",
  },
];
