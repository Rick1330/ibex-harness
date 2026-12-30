---
title: Why a successful reply can leave a partial trace
date: "2026-12-30"
author: IBEX Harness contributors
coverIndex: 4
coverLabel: Evidence delivery
tags: [operations, proxy, evidence]
readingTime: 2 min read
status: PROVISIONAL
verifiedDate: "2026-12-30"
sourceOfTruth: services/relay/README.md
description: A customer got an answer. The operator sees a gap. Follow one event from the proxy to PostgreSQL to find out whether capture or delivery needs attention.
---

## Start with the last confirmed step

Imagine a support agent answering a delivery question. The customer sees the reply at 09:14. A minute later the operator opens the trace and finds a missing span. Should the operator replay the request?

Replaying a model call could spend money twice or repeat a tool action. First, check what the system already recorded. In this **fictional example**, the operator has permission to inspect the affected tenant and knows the session and event identifiers.

| Time (UTC) | Observation | What it establishes |
| --- | --- | --- |
| 09:14:00 | The client receives the final response | The reply reached the client |
| 09:14:01 | The event appears in the PostgreSQL outbox | Capture succeeded for this event |
| 09:15:00 | The row is still pending | Delivery has yet to be confirmed |

The middle row changes the investigation. There is a durable event to follow, so the next question is what happened to delivery.

## If the event is pending

Check when the row becomes eligible for delivery. Then check whether the relay is running and configured for the intended sink. The relay defaults to off. A pending row can be entirely consistent with that configuration.

If a worker has claimed the row, look for the outcome of that attempt. A temporary sink failure can lead to a scheduled retry. A stale session fence can prevent delivery even when the sink is healthy. For a poison row, investigate the rejection reason before taking action. Bypassing the fence risks projecting data after deletion.

## If the event is absent

Check the tenant, session, time range and capture configuration before diagnosing the relay. A client response alone cannot establish that the proxy persisted evidence. The relay can only deliver a record that was written.

For a handoff, record the authorized identifiers, timestamps, observed state and next check. Leave prompts, credentials and memory text out of the ticket.

[Explore sample evidence](/demo/#evidence) or read the [relay state transitions](/docs/operations/evidence-and-relay). The [status ledger](/docs/architecture/status-and-evidence) describes the limits of the local implementation.
