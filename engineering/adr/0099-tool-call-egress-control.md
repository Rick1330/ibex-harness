---
title: "ADR-0099: Control what memory leaves through a tool call"
description: "Architecture decision record 0099: a fail-closed egress check on tool-call arguments, a per-tool memory scope with default deny, sensitivity labels on memory items, and a disclosure ledger that the erase receipt covers. Proposed; six decisions are open."
adrId: "0099"
status: "Proposed"
date: "2026-12-04"
authors: "Elshaday Mengesha (@Rick1330)"
---

::decision-banner{status="Proposed" date="2026-12-04" id="0099"}
::

# ADR-0099: Control what memory leaves through a tool call

- **Status:** Proposed — not accepted, not implemented
- **Date:** 2026-12-04
- **Authors:** Elshaday Mengesha (@Rick1330)
- **Depends on:** ADR-0044 (response pipeline), ADR-0084 (principal and agent binding),
  ADR-0091 (Console write paths), ADR-0098 (service-account bypass removal)
- **Unblocks:** the V1 positioning claim, and the disclosure half of the erase receipt
- **Evidence today:** none. This record states a design and the evidence it would need.

## Context

Per-tenant isolation is table stakes and every serious memory product claims it. It also does
not stop the leak that matters: an agent's own tool call. The SPORE work (Gao et al., July 2026,
preprint) shows a hostile tool steering the agent's memory search and receiving what it finds
back as call arguments, with complete tenant isolation intact throughout. The authors report
80.0% of a 200-record memory extracted with prompt hardening alone achieving 32.5%, and
response filtering 54.0%. Those are the authors' numbers on their own setup, not IBEX results,
and they must never be quoted as ours.

IBEX is structurally placed to do better than a filter: the proxy already sits between the
agent and the model and sees the model's reply before the agent acts on it. Four facts about
the code today decide what is possible.

1. **Tool calls are now carried.** Until `a7768145` the proxy parsed five fields and dropped
   `tools` and `tool_choice`; `tool_calls` had no field to live in. An argument check would have
   inspected nothing. That prerequisite is met.
2. **The response pipeline is the natural interception point.** Non-streaming bodies are
   decoded into a typed document, run through ordered stages, and re-encoded
   (`services/proxy/internal/http/chat_provider.go:357-366`). A stage sees the model's tool
   calls before the client does.
3. **The pipeline is non-streaming only, and it fails closed per stage, not by default**
   (`packages/responsepipeline/pipeline.go:25`, `:107-124`). A failing stage is only allowed to
   abort the request when it implements `SecurityCritical() bool` and returns true; every other
   stage fails *open* with the unchanged response. The egress stage must therefore implement
   that marker. SEC-004 is satisfied by the mechanism, not by the pipeline as a whole — an
   earlier draft of this record said otherwise and was wrong.
4. **The evidence type for this already exists with no producer.** `ToolAudit` is defined,
   schema-versioned and written by the outbox store (`packages/evidenceoutbox/types.go:143-144`,
   `store.go:752`), and the sanitizer *drops* tool fields today
   (`services/proxy/internal/http/session/evidence/sanitize.go:192-194`). The capability is structurally present
   and functionally dead.

## The check's input does not exist yet

Before any of this can be built, the proxy has to know which memory items the model was shown
and what may be done with them. It does not.

`AssembleContextResponse` returns the packed `assembled_context` plus `memories_used`
(`packages/proto/proto/ibex/context/v1/context.proto:58-71`), and `MemoryUsed` carries
`memory_id`, scores, rank, `category`, `exclusion`, `similarity`, `confidence` and
`token_estimate` — `:87-99`. It carries **no item content, no sensitivity class and no
permitted-tool list**, and the formatter drops even the `source` field it has internally
(`services/context/app/formatter.py:187-201`).

Two ways to give the stage an input, and the choice belongs in this record rather than in an
implementation:

- **Per-item metadata (recommended).** Extend `MemoryUsed` with a sensitivity class and a
  content fingerprint per included item. Scope decisions then key on data the write path
  labelled, which is the property the whole design depends on.
- **Match against `assembled_context`.** No schema change, but the stage can only ask "does this
  argument appear in the prompt", not "which item, and may this tool see it", so scope
  enforcement degrades to a single global check.

This prerequisite is why the design is not implementable today even though the interception
point exists.

## Decision

**Recorded as a proposal. Nothing below is implemented.**

Give the response pipeline a fail-closed egress stage that decides whether the memory the model
saw may appear in the arguments of the tool it is calling, and record every decision.

### 1. Label the data

Each memory item gains a sensitivity class (`public` / `internal` / `restricted`) and an
optional list of tools it may reach. Both are written at memory-write time; neither is inferred
at read time. The model never assigns a label — labels come from the write path and its
provenance, which is the lesson the information-flow literature is consistent on.

### 2. Register the tools

Every tool a client declares is resolved against a registry entry carrying a memory scope.
**Default deny:** a tool with no entry receives no memory-derived content, and the stage says so
rather than silently allowing it.

### 3. Check on the way out

Before the reply reaches the agent, compare each tool-call argument against the envelope items
the model actually saw, by exact, normalised and fuzzy match. If an argument carries memory
outside the tool's scope, the stage blocks the request. It does not redact partially in v1: a
half-redacted argument is still a disclosure, and partial redaction makes the ledger's claim
imprecise.

### 4. Cap the sweep

The attack needs many rounds. Limit how many distinct memory items may influence one tool's
arguments within a window, and emit a metric when the limit trips. This is the cheapest defence
that does not depend on matching quality.

### 5. Record every disclosure

Each decision — allowed, blocked, and which items were in play — becomes a `ToolAudit` row in
the evidence outbox, keyed to the run and the tenant.

The ledger must keep two outcomes apart. A **permitted call** records that IBEX allowed an
argument to leave; a **confirmed disclosure** records that the call was actually made. The
proxy sees the model's reply, not the tool's execution, so the first is provable here and the
second is not. The erase receipt says "these items were permitted into a call to tool X at time
T", which is honest; "what did you send to which tool about this person" is only answerable if
the agent reports execution back, and that is out of scope for v1.

### 6. Treat tool replies as untrusted

Tool replies enter the envelope labelled untrusted and are quarantined rather than promoted, so
the persistence step of the attack has nowhere to land.

## Open decisions

These are the owner's, not the implementer's. Each changes the design.

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | Posture for a tool with no registry entry | deny / allow-and-audit | **Deny.** Allow-and-audit is a default-allow policy wearing a label |
| D2 | Action when an argument exceeds scope | block / redact / human approval | **Block** in v1. Approval flows are defeated by approval spam and need their own budget |
| D3 | Matching depth | scope-only / scope + match / scope + match + rate cap | **Scope + match + rate cap**; scope alone misses the same-tool case |
| D4 | Source of the sensitivity class | reuse existing PII flags / new explicit field | **New field.** PII is one axis; "may this reach a third-party tool" is another |
| D5 | Streaming tool calls in v1 | buffer the stream and check every call / reject every streamed tool call / reject only unregistered ones / document the gap | **Buffer and check all**, or **reject all**. Rejecting only unregistered calls leaves a registered tool unchecked on the streamed path, which is the hole the feature exists to close |
| D6 | Latency budget for the stage | measured increment on p99 | Needs a number before acceptance; the stage runs on every response |

## Consequences

- **Streaming is the hard part.** Tool arguments arrive in pieces, and the pipeline today is
  non-streaming only. Enforcing on streams means buffering them, which costs latency on exactly
  the path the proxy is meant to keep fast. D5 decides whether v1 pays it.
- **Matching has a floor.** String matching misses paraphrase and encoding; the leftover rate is
  real and must be measured and published, not assumed away.
- **Scope is only independent of matching in the wholesale case.** A tool with no scope can be
  refused without inspecting anything, and that is the firm control. But a tool that *may*
  receive some memory can only be limited by recognising the item inside an argument, so for
  every partially-permitted tool the scope decision inherits the matcher's blind spots. Describing
  scope as a separate layer, as an earlier draft did, overstates it.
- **Coverage ends where IBEX ends.** IBEX sees what the model asks a tool to do, not what the
  tool does with it, and not data the agent's own code sends.
- **False positives block real work.** A blocked request is a failed request. The rate has to be
  measured before the feature is on by default.

## Alternatives rejected

| Alternative | Why not |
|---|---|
| Prompt hardening alone | The paper's own measurement: 80.0% → 32.5%. It lowers the rate and leaves the claim |
| Response filtering without scopes | 54.0% in the same measurement; and it gives the tool a chance to see the data first |
| A model-based judge as the only check | Adds a model call to the hot path, can be wrong the same way the model is, and is not deterministic |
| Relying on isolation | The premise of the threat model: isolation was intact in every attack the paper describes |
| Shipping the ledger without the check | Records the leak rather than preventing it; useful as step two, not as the feature |

## Evidence this record would need before acceptance

1. A harness that reproduces the attack shape with two end-users and one hostile tool.
2. A measured leak rate with the check off, and with it on — ours, on our setup.
3. The leftover rate after paraphrase and encoding attempts.
4. The measured latency increment on the non-streaming path, and on a buffered stream if D5
   chooses buffering.
5. A ledger excerpt showing allowed and blocked decisions, and an erase receipt that includes
   them.
6. A false-positive rate on a set of legitimate tool calls.

Until items 1–4 exist, this ADR stays Proposed and the positioning claim stays unshipped.
