# V1 execution addendum — 2026-12-05

**Title:** What the December strategy inputs propose, where memory egress control slots into the gate ladder, and the corrections to rows that are commonly cited wrongly.
**Base:** `main` at `523d5118` (2026-12-05). Every `file:line` below was opened at that commit.
**Status:** Addendum to [`37-v1-tenancy-release-plan-2026-11-15.md`](37-v1-tenancy-release-plan-2026-11-15.md), which is a dated record and is **not rewritten**. This document changes no status, promotes no ledger row, and closes no gap. Sequencing remains `37`; the gap list remains [`35`](35-v1-remaining-gaps-staged-2026-11-13.md); the gate ladder remains [`17`](17-roadmap-and-gates.md), and its G0 prohibition stays authoritative.
**Reads with:** `37` §1 (the ten decisions), `35` (the open rows), [`31`](31-v1-release-plan-2026-11-09.md) (W-wave map), [`00`](00-status-and-evidence.md) (claim vocabulary).

Three words are used precisely below. **Recorded** means an accepted repository record says it (an ADR with status
`Accepted`, a `37`/`36` decision, a ledger row). **Proposed** means a strategy document recommends it and no record
adopts it. **Absent** means nothing exists in the tree.

## 1. What changed since 2026-11-15

Three things, and none of them is a status change.

1. **A downloaded positioning review *proposes* a new headline.** It recommends replacing "isolation is the hook" with
   *control and prove what memory leaves through a tool call*, making isolation the base layer. This is **proposed, not
   recorded**: no decision in `37` or `36` names egress (the only match in `37` is the word "regresses", `37:188`);
   [`ADR-0099`](../adr/0099-tool-call-egress-control.md):15 reads "Proposed — not accepted, not implemented"; `35:324`
   and `site/app/data/ledger.ts:99` both record G9 as `PROPOSED` — "Specified only. No runtime or acceptance evidence."
   It does not change what v1 promises.
2. **Six strategy inputs were reconciled** against this tree — the V1 plan, the business plan, the audience/launch plan,
   the founder communication guide, the positioning review and the signal plan. Where they disagree with `37`, `37`
   wins; where they disagree with each other, the newer wins (the review retracts its own earlier licence advice).
3. **A documentation/code drift appeared.** `ADR-0099:15` says "not implemented", but a static, opt-in tool **name**
   allowlist exists and is wired in code (`packages/responsepipeline/tool_scope.go`; `IBEX_TOOL_EGRESS` default `off` at
   `services/proxy/internal/config/env_config.go:36`; the stage is installed at
   `services/proxy/internal/bootstrap/responsepipeline.go:74`). That slice never inspects arguments and runs only on
   non-streaming chat (`services/proxy/internal/http/chat_provider.go:313`), so it is not evidence that G9 is satisfied
   and this document does not promote the row. The ADR's status line is inaccurate about the code and should be
   corrected; the `PROPOSED` gate status is not affected by that correction.

## 2. What `37` settled, and is not re-opened here

- **`durable-before-ack` is not claimed** (`37` decision 4). A reversal needs a `37` amendment.
- **Off-host backup is not in v1** (`37:20`), so **signed RPO/RTO numbers are not v1 requirements per `37`** — `35:444`
  asserts the opposite and that conflict is unresolved (§5); `P0-09` and `P0-11` are reclassified, not closed. **This does not remove the restore drill:** see §5.
- **No benchmark number is published for v1** (`37:22`); `P0-20` and `D03` narrow to provenance.
- **Console 1.0 is login plus mutations** (`37` decision 2), so core Console writes are in scope and only the **platform
  tier** write flows are excluded.

## 3. Memory egress control is not a V1 capability

The proposal maps onto gates that already exist; it creates no new one:

| Piece | Gate | Blocked because |
|---|---|---|
| Memory classification (sensitivity, permitted tools) | G6 | no column and no write-path field; a schema change |
| Per-tool scope authority, tenant-scoped | G9 | only a process-wide env allowlist exists; no per-org authority |
| Fail-closed argument check | G5 | the stage mechanism exists, the input it needs does not |
| Disclosure record on the erase receipt | G4 | no live disclosure producer: `packages/evidenceoutbox/store.go:206-219` has the writer, but nothing populates `RunInput.Tools`, and `sanitizeNestedEvidence` drops tool fields (`services/proxy/internal/http/session/evidence/sanitize.go:192`) |

**Two facts that bound any claim.** Streaming and `/v1/responses` bypass the response pipeline entirely,
and `packages/provider/openaicompatible/stream_accumulator.go:133,162` tracks only `delta.content` —
`delta.tool_calls` is discarded. A check that runs only on non-streaming chat is therefore **not
fail-closed for the product**, which is why ADR-0099's D5 is a decision and not a detail.

## 4. Where the proposal would slot into `37`'s stages

`37`'s four stages are unchanged. If the owner adopts the proposal, two insertions are needed:

- **Before stage 2** (isolation and erasure evidence): the **subject dimension** (`subject_id` across
  memories, sessions, traces, evidence). Without it, no per-person erase receipt is possible; today
  reads are scoped by `org_id` + `agent_id` only. It is a prerequisite for the receipt half of an
  egress claim, not for the check itself.
- **Inside stage 3** (release integrity): provenance for any published number, already `37` decision 5.

The dependency chain for the check itself, with parallelism marked: classification (G6) ∥ subject ADR →
`MemoryUsed` gains sensitivity and a content fingerprint → proxy retains per-item envelope data →
tenant-scoped tool-scope authority (G9) → argument-matching stage (G5) ∥ streaming posture (D5) →
disclosure producer (G4) → measured latency before default-on.

## 5. Corrections to rows that get cited wrongly

Each row below corrects a misreading that has already appeared in planning text.

| Commonly said | Correct reading, with the text |
|---|---|
| `P0-09`–`P0-11` are all post-v1, so v1 needs no restore drill | **Three different things.** (1) **Off-host backup** — excluded: "Off-host backup \| **Not in v1.**" (`37:20`). (2) **Same-host, in-profile restore drill** — *required*: Stage 2's exit is "a **committed** drill report with a PITR mechanism" (`37:51`), and `P0-10` (committed PITR evidence) stays in stage-2 scope (`37:61`). (3) **Signed RPO/RTO numbers** — not required: "RPO/RTO stay unsigned" (`37:20`), `D-D` moves post-v1. So `P0-09` and `P0-11` are reclassified; **`P0-10` is still a v1 exit item** (`35:151`: the tracked report is a `pg_dump` fallback with `rpo_pass: false` and no committed PITR run) |
| `P0-20` is a chat p99 | It is HNSW and ranking-quality **provenance** — "HNSW runs carry no provenance; the ranking baseline lacks `sha`, gold-set hash and seed" (`35:276`). The latency rows are separate: `P1-52` "the 20 ms proxy figure is a target; no published full-chat p99" (`35:291`), `P1-39` context 50/100 ms unmeasured (`35:287`), `GAP-004` the ms claims "conflict and are unmeasured" (`35:299`) |
| No p99 is a v1 requirement | True, and stated at the right level: ADR-0097 §10 excludes "Hosted or measured SLOs; no p99 claim, and no benchmark result is an SLO" (`ADR-0097:210`), and `37:65` groups `P1-52`/`GAP-004` under "provenance for anything cited; the p99 stays a target". That is a statement about **publication and acceptance**, not about whether latency is measured: benchmark-v2 ranking quality (`P0-20`), proxy latency (`P1-52`) and context latency (`P1-39`) are three axes and none is closed |
| `P0-05` is deletion certification | It is the **Console mutation** row. `P0-06` is not deletion either — it is the capability-DSN/RLS posture row (`35:209`). Deletion certification has no P0 row; it is a ledger limitation on the memory substrate (`00:27`) and lives in `S09`, `GAP-007` and `R05` (`35:234`, `35:225`, `35:160`); `S10` closed with PR #1260 and is counted closed at `35:387` |
| "84 open rows" | That is `37`'s stale count (`37:8`). `35` stages **75 open rows, 10 of them P0** (`35:383-388`) at this base |

**One contradiction between records, recorded and not resolved here.** `37:51` and decision 3 (`37:20`) define the
Stage 2 exit in terms of a **committed** drill and leave RPO/RTO unsigned. `35`'s §9 open question 3 (`35:444`) says
the opposite: "Stage 2's exit gate is defined in terms of a *signed* target; without D-D the drill can be measured but
not passed." Both cannot govern. The owner must rule which sentence controls stage 2, because it decides whether
`P0-10` can close without `D-D`. Related citation drift: `37:35` cites `35:148,150` for `P0-09`/`P0-11`; the actual
rows are `35:150` and `35:152`.

## 6. What is authorised before the freeze exits

`17:22` is the prohibition: no new service/package boundary, database lifecycle, provider adapter, write-capable tool,
budget-enforcement change or model integration "may be treated as implementation-ready before the documentation and
contract freeze is accepted". Documentation, review evidence and test-matrix preparation are not on that list, so they
are permitted. The narrower sentence at `17:30` — "the only permitted work **on issue #935** is documentation, review
evidence, and contract/test-matrix preparation" — governs issue #935, not every document in the tree.

The freeze has **no recorded exit**: `00:3` records five shapes accepted on 2026-10-10, scoped to "contract text and
safety semantics only", with no independent reviewer named, and `17:24` states the reference "records the packet
location only; it is not a G0 exit".

Permitted now, no owner decision and no running environment:

- **Record-only closings** that `37` already decided: decision 3's reclassification, decision 4 (`D4`, `D11`),
  decision 6 (`S13`), decision 7 (`O04`), decision 8 (`P1-46`), decision 9 (the Helm exclusion line), and decision 5's
  "no v2 number is *claimed*" wording. These are ledger/register edits, i.e. documentation.
- **The `ADR-0099:15` correction** — documentation, and the same class as §1 item 3.
- **Contract/test-matrix preparation**, of which the egress packet is one instance. A second, independent instance is
  the **`P0-10` evidence contract** in §7. Writing it needs no database; running it does.

Authorised in principle but **stage-blocked**, so not now: `v1-smoke` as a release criterion (`37:65`), the claims
checker and `P1-11` required-check contexts (`37:65`, and the latter needs a `gh api` write), and Console core
mutations `P0-05` (`37:69`, stage 4, and its verification needs Postgres/Compose). `36` authorises no implementation at
all: "Nothing here is implemented by the stage-3 pass that writes it" (`36:6`).

## 7. Recommended first chunk after this addendum

**The `P0-10` evidence contract** — one file, contract/test-matrix preparation: what a committed PITR report must
contain before `35:151` can close. No schema, no proto, no proxy, and no database needed to write it. It does not close
`P0-10`; the exit criterion is a committed report (`37:51`). What it does is turn an open-ended row into a checkable
list, which is exactly the pre-exit work `17:22` leaves permitted.

Its blocker is the §5 ruling: until the owner says whether the signed-target sentence (`35:444`) governs stage 2, the
contract has to carry both readings as explicit alternatives rather than pick one.

The egress G0 packet remains the right chunk **if** the owner takes decision §8.1 first. Writing a packet for a
proposal nobody has adopted spends attention on the wrong problem.

## 8. Decisions only the owner can take

Seven questions, of which four cover ADR-0099's six decisions (`D1`–`D6`, `ADR-0099:138-143`).

1. **Headline.** Launch on isolation plus erase with honest labels, or hold the public launch until an egress slice
   exists. Nothing records a decision either way today.
2. **Subject identity.** Header, signed token claim, or both; who mints it; opaque or hashed per org.
3. **Classification source** (`D4`). A new sensitivity field, or reuse the PII/quarantine flags — different axes.
4. **Tool-scope authority and matching depth** (`D1`, `D3`). Extend the static allowlist, add a signed `PolicySnapshot`
   field, or build a tenant registry; and is default-deny the v1 posture?
5. **Streaming** (`D5`). Buffer and check every call, or refuse streamed tool calls.
6. **Breach action and receipt meaning** (`D2`, `D6`). Block, redact or ask; and is "IBEX permitted this item into a
   call to tool X" an acceptable erase-receipt claim, given the proxy never sees execution? `D6`'s latency budget
   belongs here.
7. **People, and the Stage 2 sentence.** Name a second maintainer and an independent reviewer, or accept that no claim
   may say "independently reviewed"; and rule on the `37:51`/`35:444` conflict in §5.

## 9. Launchable proof versus v1.0

- **Launchable proof** — labelled "proven, not accepted". Needs: the `v1-single-node` start record, the route-level
  cross-tenant refusal, auth→proxy chat with context injection, memory write then search, Console read through the edge
  via the existing session-BFF demo path (this does **not** claim the `P0-04` clean-browser journey), and a "works
  today / not done" table.
- **v1.0** — ADR-0097's six Evidence bullets (`ADR-0097:263-273`), including bullet 6, a `v0.1.9`→1.0 upgrade and
  rollback rehearsal, on the `v1-single-node` profile (ADR-0097) with its row at `shipped-accepted` — today `00:39`
  records that profile as `shipped-local` — and every P0 row closed or waived in writing.

**Non-goals, already decided by the repository and not re-opened here:** hosted cloud, HA, Kubernetes and any rolling
upgrade (ADR-0097 §10); the platform-tier Console surfaces (ADR-0090, ADR-0097 §10) — core Console mutations are in
scope per `37` decision 2, and that is `P0-05`; extra providers, graph, A2A, marketplace and sandbox (G11);
`DecisionService` (G10); SDK publication until the names are reserved; off-host backup and signed RPO/RTO (`37:20`).
The business plan's "dedicated instances" would need an ADR-0097 amendment before it can be quoted.

## 10. Claims that may not be published yet

Not caution — the ledger and the cited records say so: "production-ready", "complete", "supported", "hosted", "HA",
"measured SLO", "p99 ≤20 ms", "isolation is proven", "deletion is certified", "durable before acknowledgement",
"audit-grade", "independently reviewed", "benchmark leadership", "SDKs on PyPI/npm", and **"memory egress control"**,
which is a proposal and not a capability (`35:324`).

## 11. Definition of v1 acceptance

`v1.0.0` is claimable only when the `v1-single-node` profile (ADR-0097) reaches `shipped-accepted` — its row is
`shipped-local` today (`00:39`) — and:

1. ADR-0097's six Evidence bullets each have a published artefact, including the bullet 6 upgrade/rollback rehearsal;
2. no P0 row from `35` is open without a written waiver;
3. the two-tenant browser journey and the full-store isolation matrix are recorded;
4. deletion certification reaches derived copies, with probe queries on the receipt (`S09`, `GAP-007`, `R05`);
5. a committed in-profile restore drill with a PITR mechanism exists (`37:51`) — unless the owner rules that the
   signed-target sentence (`35:444`) governs, in which case `D-D` must land first; off-host backup stays out either way;
6. any published number carries provenance (`P0-20`); no p99 is claimed (ADR-0097 §10);
7. every claim in `README.md` and the site resolves to a `shipped-accepted` ledger row.

Until then the honest label is "proven, not accepted".
