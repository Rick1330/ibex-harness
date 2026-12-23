# Accepted static-analysis findings

Findings that are **not fixed outright** — suppressed inline at the call site, or accepted — with the reason each is not
a defect to correct. This file exists so that a disposition is checkable by the next person instead of being inferred
from an empty issue list.

## The rule

A finding is closed in exactly one of three ways:

1. **Fixed** — the code changes.
2. **Suppressed inline** — a false positive is narrowed to one rule at one call site, with the rule id and the reason
   in a `nosemgrep` comment next to the code, and the reasoning recorded here so the suppression stays reviewable.
   `engineering/agent-playbook.md` §6.1 requires the narrowest scope that covers the true positive, never whole-file
   or whole-rule.
3. **Accepted here** — a written justification records why it is not actionable, and the finding stays visible in the
   scanner.

A finding that cannot be fixed without changing an artefact the repository must not change is accepted here and marked
as accepted in SonarQube. It is **never** suppressed inline: an inline suppression hides the finding from the next
reader and from the next scanner run, which defeats the purpose of this record. The Codacy false positives below are
the other case: each is a single rule at a single call site, the reason sits next to the code, and the alternative —
Codacy can only exclude a whole file — was rejected because it would hide every other line of the file. If a finding
below is later fixed or the reason stops holding, delete its row and say so in the change that removes it.

---

## Disposition summary

| Tool | Findings | Disposition |
|---|---|---|
| SonarQube | 45 | Accepted — 30 `docker:S8431` and 15 `plsql:S1192`; see both sections below |
| Codacy (Opengrep and Pylint) | 42 | 42 suppressed at the call site (41 Opengrep, 1 Pylint) — see "Codacy `Error` findings" below |

The Codacy set closes as **42 suppressed at the call site** — 41 Opengrep findings and the Pylint `E1120` disable.
**Zero** were fixed at the cause and **zero** files were excluded, so the 42 is accounted for without claiming a code
change that did not happen. Each suppression names one rule at one call site and carries its reason in the comment;
the reason for choosing that form over a file exclusion is recorded in that section. The sections after it
cover other findings and are not in the count.

---

## `plsql:S1192` — duplicated string literal in migration SQL (15 open findings)

The rule asks that a repeated string literal be replaced by a named constant. In these files that remedy either does
not exist in the language context or would require rewriting an artefact that must not change. Two sub-classes:

### 1. Declarative DDL/DML has no constant mechanism

`infra/migrations/postgres/000004_rls.up.sql:7` repeats `'app.current_org_id'` across `CREATE POLICY` statements, and
`infra/scripts/seed_dev.sql:17,21,26` repeats values across `INSERT … VALUES`. Outside a `BEGIN … END` block there is
no `DECLARE`, no variable, no constant: the literal is the only way to write it. The rule's remedy does not exist in
this language context.

The same is true of DDL that happens to sit inside a `DO` block (an enum label in `CREATE TYPE` cannot be a variable)
and of `LANGUAGE sql` function bodies, which have no `DECLARE` section at all.

### 2. Applied migrations are immutable

These findings sit inside PL/pgSQL bodies that do have a `DECLARE` section, so a `CONSTANT` declaration **is**
possible. They are still not fixed: these files are applied migrations. Rewriting one changes the artefact every
environment has already run, and the migration set is forward-only by decision — ADR-0005 §4 ("No automated `down`;
use expand-contract and forward-only migrations"), restated in `engineering/DEPLOYMENT.md` §7.2, ADR-0097 §9, and
ADR-0098 §6. Satisfying a style rule is not a reason to rewrite schema history.

How strongly that rule binds depends on the migration version, and for the released range the difference is mechanical
rather than conventional:

- **At or below `000039`** (the last version in release v0.1.9) immutability is enforced by a test.
  `infra/migrations/postgres/testdata/released/v0.1.9.sha256` pins the SHA-256 digest of all 78 files (39 migrations, up
  and down), and `TestUnit_ReleasedMigrationSetImmutable` in
  `infra/migrations/postgres/migrate_released_set_test.go` fails when a pinned file is edited, removed, or renumbered.
  The test runs in `db-migrate-smoke`, which gates through `ci-gate-go`. Editing a migration in this range is a red
  build, not a review conversation.
- **Above `000039`** there is no checksum pin. Those files rest on ADR-0005 §4 and review alone: forward-only by
  decision, with nothing mechanical preventing an edit.

That distinction does not strengthen the case for this sub-class's findings, and it would be misleading to imply it
does. Every sub-class 2 finding (rows 1, 2, 4, and 6) is above `000039`, so the reason for leaving each of them alone is
ADR-0005 §4 and review, not the pin. The three findings at or below the boundary (rows 10, 11, and 15) are sub-class 1:
they are immutable *and* their remedy does not exist in the language context.

### Finding list

Line and literal verified with `sed -n` against the working tree. "Reported" is the duplicate count SonarQube
reports; "Seen" is the occurrence count measured in the file.

| # | File:line | Literal | Reported | Seen | Sub-class | Context |
|---|---|---|---|---|---|---|
| 1 | `000076_retention_sweep.up.sql:60` | `'invalid_parameter_value'` | 6x | 6 | 2 | `RAISE … USING ERRCODE =` in a PL/pgSQL function with `DECLARE` |
| 2 | `000076_retention_sweep.up.sql:71` | `'[scrubbed]'` | 4x | 4 | 2 | `UPDATE … SET exception_message/traceback`; 4 occurrences across 3 lines |
| 3 | `000074_memory_lifecycle_erasure_state.up.sql:30` | `'pending'` | 3x | 3 | 1 | top-level `ALTER TABLE … DEFAULT`, not a function body |
| 4 | `000069_bootstrap_definers.up.sql:181` | `'active'` | 7x | 7 | 2 | `VALUES (…)` inside a PL/pgSQL bootstrap function with `DECLARE` |
| 5 | `000069_bootstrap_definers.up.sql:257` | `'owner'` | 3x | 3 | 1 | inside a `LANGUAGE sql` body — no `DECLARE` section |
| 6 | `000064_service_role_model.up.sql:48` | `'ibex_worker'` | 4x | 4 | 2 | `IF NOT EXISTS (… rolname = …)` inside a `DO` block with `DECLARE` |
| 7 | `000046_budget_reservations.up.sql:16` | `'claimed'` | 5x | 5 | 1 | `CHECK (state IN (…))` in a top-level `CREATE TABLE` |
| 8 | `000046_budget_reservations.up.sql:16` | `'finalized'` | 3x | 3 | 1 | second finding on the same line, same `CHECK` list |
| 9 | `000043_idempotency_ledger.up.sql:8` | `'finalized'` | 3x | 3 | 1 | `CHECK (state IN (…))` in a top-level `CREATE TABLE` |
| 10 | `000020_memory_conflict_escalation_status_enum.up.sql:9` | `'pending'` | 3x | 3 | 1 | enum label in `CREATE TYPE` inside a `DO` block; DDL cannot take a variable |
| 11 | `000019_create_memory_conflict_escalations.up.sql:13` | `'pending'` | 3x | 3 | 1 | `DEFAULT` in a top-level `CREATE TABLE` |
| 12 | `infra/scripts/seed_dev.sql:17` | `'00000000-0000-0000-0000-000000000001'` | 6x | 6 | 1 | dev org UUID in `INSERT … VALUES` |
| 13 | `infra/scripts/seed_dev.sql:21` | `'active'` | 3x | 3 | 1 | `INSERT … VALUES` |
| 14 | `infra/scripts/seed_dev.sql:26` | `'00000000-0000-0000-0000-000000000002'` | 3x | 3 | 1 | dev user UUID in `INSERT … VALUES` |
| 15 | `000004_rls.up.sql:7` | `'app.current_org_id'` | 4x | 4 | 1 | `current_setting(…)` inside `CREATE POLICY … USING` |

Notes on the list:

- Every file and line above resolves to the literal shown. No stale line numbers were found.
- Row 9: the `CHECK` list also contains `'claimed'`, but it occurs only twice in that file, so the 3x finding is
  `'finalized'` (also used in the two-branch `CHECK` at lines 16–17).
- Rows 3, 5, 7, 8, 9, 10, 11 are **not** inside a PL/pgSQL body that could hold a `CONSTANT`, despite living in
  migrations that also contain function bodies. They are sub-class 1 by mechanism, not sub-class 2.
- Row 5 is inside a function, but a `LANGUAGE sql` body has no `DECLARE`; hoisting `'owner'` would need a
  `LANGUAGE plpgsql` rewrite, which is a behaviour change, not a constant extraction.

### Which constraint applies to which finding

The released-set pin stops at `000039`, so the 15 findings do not all rest on the same rule. The split:

| Constraint | Rows | Count |
|---|---|---|
| Pinned by `v0.1.9.sha256` — version ≤ 39 | 10, 11, 15 | 3 |
| ADR-0005 §4 and review only — version > 39 | 1–9 | 9 |
| Neither: not a migration | 12, 13, 14 | 3 |

Rows 10, 11, and 15 are the only ones the pin protects, and each is sub-class 1, so the pin is not what carries them.
Rows 1–9 are applied migrations that the pin does not cover: of those, rows 1, 2, 4, and 6 rely on immutability
(sub-class 2) and therefore on ADR-0005 §4 plus review; rows 3, 5, 7, 8, and 9 are sub-class 1 and do not rely on it.
Rows 12–14 live in `infra/scripts/seed_dev.sql`, a development seed script, which neither the pin nor the forward-only
rule governs; they are accepted on the sub-class 1 ground alone.

---

## Residual risk

- Immutability is mechanical only up to `000039`. Above that boundary the forward-only rule is still enforced by
  review, not by a test, and the four sub-class 2 findings (rows 1, 2, 4, 6) sit in that unpinned range. Pinning a
  newer released tag is what would extend the guarantee to them.
- 11 of the 15 findings are sub-class 1 and will never be fixable in place. A future squash or baseline reset is the
  only event that would make them fixable.

## Re-audit trigger

Revisit this record if migrations stop being immutable (for example a squash or a baseline reset), or if Sonar's
profile stops flagging `S1192` for SQL. In the first case rows 1, 2, 4, and 6 become fixable with a `CONSTANT` and the
remaining rows should be re-checked against the rewritten files; in the second the whole section can be closed.

---

## `docker:S8431` — tag plus digest on service Dockerfile `FROM` lines (30 open findings)

`services/api/Dockerfile:13,40` and 28 other `FROM` lines across the 11 service Dockerfiles carry both a
ledger-matched version tag and a digest, for example `python:3.12-slim-bookworm@sha256:44cf1793…`. The tag
selects the intended Dependabot update line; Dependabot resolves a digest-only reference against `latest`,
which would propose wrong-version base updates. The digest remains the immutable content pin, so dropping
the tag restores that Dependabot defect while dropping the digest loses content integrity. Both are
intentional; the findings stay visible in the scanner and are accepted here rather than suppressed inline
or by a whole-rule disable.

### Finding list (30 findings)

All 30 are `docker:S8431` — "Use either the version tag or the digest for the image instead of both."
(`MAJOR`, `MAINTAINABILITY=MEDIUM`), observed by the local SonarQube MCP `analyze_code_snippet`
(server `1.32.0.5118`, IaC plugin `2.30.0.25322`), one per tagged `FROM` line:

| File | `FROM` lines | Image tags (digests unchanged) |
|---|---|---|
| `services/api/Dockerfile` | 11, 13, 40 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.12-slim-bookworm` ×2 |
| `services/auth/Dockerfile` | 3, 16 | `golang:1.26.12-alpine3.24`; `debian:trixie-slim` |
| `services/console/Dockerfile` | 45, 70 | `node:22-bookworm-slim` ×2 |
| `services/context/Dockerfile` | 29, 39, 68, 90 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.12-slim-bookworm` ×3 |
| `services/embedder/Dockerfile` | 17, 22, 44 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.12-slim-bookworm` ×2 |
| `services/mcp-memory/Dockerfile` | 15, 20, 56 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.13-slim-bookworm` ×2 |
| `services/mcp-operator/Dockerfile` | 22, 27, 73 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.13-slim-bookworm` ×2 |
| `services/memory/Dockerfile` | 11, 13, 42 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.12-slim-bookworm` ×2 |
| `services/proxy/Dockerfile` | 3, 17 | `golang:1.26.12-alpine3.24`; `debian:trixie-slim` |
| `services/relay/Dockerfile` | 21, 32 | `golang:1.26.12-alpine3.24`; `debian:trixie-slim` |
| `services/worker/Dockerfile` | 13, 15, 39 | `ghcr.io/astral-sh/uv:0.7.20`; `python:3.12-slim-bookworm` ×2 |

SonarSource staff confirmed that `docker:S8431` false-positives in PR analysis when an unchanged
Renovate/Dependabot config is omitted from the analysis context, and the SonarQube Cloud fix went live
2026-11-20 in the [SonarSource community thread](https://community.sonarsource.com/t/false-positive-in-docker-s8431-during-pr-analysis-when-renovate-json-is-unchanged/190393).
The local MCP image (built 2026-11-10) predates that Cloud fix and snippet analysis has no repository or
Dependabot config context, so these 30 local findings are recorded as accepted, not fixed or suppressed.
A fresh PR SonarCloud analysis on the pushed tree is still required.

### Re-evaluation trigger

Remove this section and its 30 findings from the disposition summary once a fresh PR SonarCloud analysis
on or after 2026-11-20 no longer reports them (the Cloud fix sees `.github/dependabot.yml` in context), or
if the service Dockerfiles stop carrying both tag and digest, or if `docker:S8431` changes its scope. Do
not add inline or whole-rule suppression; the finding stays visible in the scanner instead.

---

## Codacy `Error` findings (42 findings: 42 suppressed at the call site)

Codacy reported 42 `Error`-severity findings on `main` when this set was triaged. Grouped by rule:

| Rule | Tool | Findings |
|---|---|---|
| `Semgrep_go_sql_rule-concat-sqli` | Opengrep | 39 |
| `Semgrep_python.django.security.injection.raw-html-format.raw-html-format` | Opengrep | 1 |
| `Semgrep_codacy.bash.security.hard-coded-password` | Opengrep | 1 |
| `PyLintPython3_E1120` | Pylint | 1 |

| Disposition | Findings | Files | Mechanism |
|---|---|---|---|
| Suppressed at the call site | 42 | 22 | 41 × `// nosemgrep: <rule>`; 1 × `# pylint: disable=<rule>` — each on, or immediately above, one call site, reason inline |
| Fixed at the cause | 0 | 0 | — |
| Excluded by file | 0 | 0 | — |
| **Total** | **42** | **22** | |

### Why the suppression is inline rather than by file

Codacy's `.codacy.yml` can only ignore whole files or globs, not a single finding. Excluding the 17 `_test.go` files
that carry the 37 fixture findings would also hide every *other* Opengrep finding in those files, and excluding
`store.go`, `ledger.go`, `budget.py`, or `pgcapability.sh` would do the same to production code.
`engineering/agent-playbook.md` §6.1 requires a suppression to be "the narrowest scope that covers the true positive …
**never whole-file or whole-rule**. A blanket disable is itself a finding." Each of the 42 findings is therefore
suppressed at its call site: one rule id, one reason, on the flagged line or the line immediately above a multi-line
call. The Pylint `E1120` disable is scoped inline to the one constructor call on the same terms. The rule id is the
Semgrep id without the tool prefix (`go_sql_rule-concat-sqli`, not
`Semgrep_go_sql_rule-concat-sqli`), matching the form the Opengrep SSRF suppression in this repository already uses.

### Why `concat-sqli` fires on all 39 sites

`Semgrep_go_sql_rule-concat-sqli` fires on **every parameterised Go query whose bound argument is a computed value**.
Its sink is any call to `Exec`/`Query`/`QueryRow` and its sources include `fmt.Sprintf(...)`, string concatenation, and
`strings.Builder.String()`, so a value built with one of those and then passed as a `$n` argument is reported as if the
statement text carried it. **The statement itself is never inspected.** The relay fixture is the clearest case: the
taint that reaches its sinks is `"Org "+slug` (literal on the left), which flows through `insertOrg` into `orgID`, not
`uuid.NewString()+"@example.com"` (literal on the right), which the rule does not treat as a source. In all 39 cases
the statement is a literal or a test-authored constant with `$n` placeholders — in two fixtures a test-authored
fragment from a local table is concatenated into it — and the flagged value is a bound argument. Two findings carry a
`fmt.Sprintf`-built payload that is bound as `$8::jsonb`/`$5::interval`, not statement text. Keeping that explanation
here is what makes the suppression reviewable.

### Suppressed at the call site: `services/mcp-memory/app/stdio_main.py:54` — Pylint `E1120`

Pylint reports "No value for argument `enforcer` in constructor call" on `McpServerWiring(...)`. This
is the documented false positive from `AGENTS.md`: both MCP services define a top-level `app.server`
module, and a repo-root analysis resolves `from app.server import McpServerWiring` to the *other*
service's wiring class, which takes `enforcer` and `registry`. This service's class takes `audit`,
`memory_client`, `agent_verifier`, and `rate_limiter`, and the call passes exactly those.

This is a **suppression, not a fix**: the code is unchanged and the finding is silenced by an inline,
rule-scoped `# pylint: disable=no-value-for-parameter` on the constructor call itself. It has the same
standing as the 41 Opengrep suppressions in this section — one rule, one call site, reason inline — and
no finding in the Codacy set required a code change. The disable uses the same documented form that
`services/mcp-memory/app/descriptors.py:42` and `services/mcp-operator/app/descriptors.py:52` already
carry.

### Suppressed 1: `packages/evidenceoutbox/store.go:550` — `concat-sqli`

The flagged call is `tx.ExecContext(ctx, <statement>, rowID, w.OrgID, …, raw, digest, …)` in
`enqueueOutbox`. The statement is a backtick string literal containing `$1`–`$11`; every value is a
bound argument and nothing is concatenated into the SQL text. The taint path the rule follows is
inside the payload, not the query: `addProducerMetadata` (same file) builds the payload with
`fmt.Sprintf("%q", class)`, which taints the bytes returned by `marshalOutboxPayload`, and those
bytes are passed as the `$8::jsonb` argument.

What would change the answer: the payload bytes or any other value being formatted into the
statement text instead of bound, or the rule ceasing to treat a bound argument as a sink.

### Suppressed 2: `packages/idempotency/ledger.go:135` — `concat-sqli`

Same rule, same mechanism. The flagged call is
`tx.QueryRowContext(ctx, insertLedgerSQL, p.OrgID, p.AgentID, key, requestHash, fmt.Sprintf("%f seconds", …))`.
`insertLedgerSQL` is a package-level constant with `$1`–`$5` placeholders; the only rule source on the
line is the lease interval formatted with `fmt.Sprintf` and passed as the `$5::interval` argument.

Codacy reports this as a fourth non-test finding under the same rule. It is the same false positive,
so it is suppressed at the call site like the rest.

What would change the answer: the lease interval, the key, or the request hash being formatted into
the statement text instead of bound.

### Suppressed 3: `services/context/app/budget.py:121` — `raw-html-format`

The flagged line is `return f'<ibex_memory nonce="{nonce}">'` in `_memory_open_tag_for_estimate`. Its
only caller is `_framing_sentence_for_estimate`, whose only caller is `_framing_overhead_text`, which
is reached from `BudgetCalculator.calculate` with `nonce = representative_nonce(request.nonce_bytes)`.
`representative_nonce` (line 89) returns `"A" * length` with `length` derived from `nonce_bytes`
clamped to `MAX_NONCE_BYTES`: a configuration integer, never request content. The string is a token
estimator's placeholder and is never served to a browser.

What would change the answer: a caller passing request-derived text as `nonce`, or this helper being
reused to build HTML that is actually rendered.

### Suppressed 4: `infra/scripts/lib/pgcapability.sh:68` — `hard-coded-password`

The flagged line is `local password="${3:-}"`, the empty default for the optional third argument of
`capability_dsn`. No literal credential is assigned: the value is either the caller's override or,
on the next branch, the output of `capability_password`. Every production caller
(`infra/scripts/*.sh`, `benchmarks/scripts/start_proxy_stack.sh`) passes two arguments; the third is
used only by `infra/tests/pgcapability/test_pgcapability.py` to test percent-encoding of a hostile
verifier.

The `nosemgrep` comment that already existed on line 71 suppresses the `capability_password` call on
line 72, not this assignment, so this finding needed its own comment. Both are present now: one
suppression per rule at one call site, not one comment covering the function.

What would change the answer: a literal password being assigned at this line, or the `${3:-}` override
becoming reachable from a production caller.

### Residual risk

- Each suppression is tied to the rule id string in its comment. If Opengrep renames a rule, the
  comment silently stops suppressing and the finding returns. That is the intended failure mode — it
  is visible, not silent — and the fix is to update the id here and at the call sites together.
- None of these 21 files is excluded for Opengrep, so a *new* finding in any of them is still reported.
  That is the property a file-level exclude would have destroyed.
- Whether Codacy honours `nosemgrep` in-source is confirmed by the next Codacy analysis on the pull
  request, not by this record. If a finding persists with the correct rule id in place, the fallback is
  to retain that finding with a written justification (as this section did before) rather than re-add a
  file exclusion.
- Codacy's Opengrep wrapper passes `--taint-intrafile`. Run locally with that flag, Opengrep 2.1.0 also
  flags `concat-sqli` calls that Codacy does not report on `main` at `eb406b30`. The files it analyses that
  contain them are `restore_replay_integration_test.go` and `tenancy_provision_integration_test.go`
  under `infra/migrations/postgres/`, and `packages/idempotency/ledger.go`. They are not suppressed,
  because that would exceed the reported set. Codacy reported one such call, in
  `migrate_relay_fence_checker_integration_test.go`, only when it analysed that file again for a pull
  request that changed it (the sixth finding in the last section).

### Re-audit trigger

Revisit this record if Opengrep's `concat-sqli` source list changes — it currently matches
`fmt.Sprintf(...)`, `"..." + $X` with the literal on the left, and `strings.Builder.String()` — if
`representative_nonce` stops being the only source of the framing nonce, if `capability_dsn` gains a
caller that passes a literal password, or if any of the 42 suppressed call sites is edited so that the
suppression no longer sits next to the flagged expression.

---

## `b2_probe` subprocess executions (2 Opengrep, 2 Bandit — PR #1387)

The v1 B2 probe helper is the only place the probe starts a process. Four findings are suppressed at the call site
rather than fixed, because no honest code change makes a variable-but-trusted argv static, and Codacy can only exclude
whole files:

| Rule | Tool | Site | Reason |
|---|---|---|---|
| `Bandit_B404` | Bandit | `infra/scripts/probes/b2_provenance.py:14`, `infra/scripts/probes/b2_transports.py:20` | `subprocess` is required to run `git` (source identity) and `dev-tool.sh v1 memory-http` (the adapter). No argv element is user input; neither call uses a shell. |
| `Bandit_B603` | Bandit | `infra/scripts/probes/b2_transports.py:465` | `SubprocessExecutor.run` is the single execution point. argv is the repository's own dev-tool script plus the static subcommand `v1 memory-http`; the request body travels on stdin. |
| `dangerous-subprocess-use-audit` | Opengrep | `infra/scripts/probes/b2_transports.py:464-465` | Fires on any `subprocess.run` whose first argument is not a literal. The argument is built from module constants and the repository's own script path. |
| `subprocess-injection` | Opengrep | `infra/scripts/probes/b2_transports.py:465` | The taint source is the `argv` parameter itself. No request, environment value, or response body reaches it. |

The call is at `b2_transports.py:465`, with the `nosemgrep` comment on the line above it at 464 and the `nosec` on the call line itself.

The Opengrep suppression is the rule id without the tool prefix, on the line immediately above the multi-line call;
`# nosec B603 B607` sits on the call line itself, so Bandit and Opengrep are each satisfied at the one site.

What would change the answer: any argv element derived from probe input, the environment, or a response body; or a
second caller of `SubprocessExecutor.run` that passes a different command.

### `b2_probe` unused imports (2 Prospector F401 — same PR)

`infra/scripts/probes/b2_probe.py` imported `b2_transports`, `Response`, and `SubprocessExecutor` without using them.
All three are **fixed at the cause**: the imports were removed and `infra/tests/b2_probe/test_transports.py` now imports
`b2_transports` directly. Fixed findings are not recorded as accepted findings, which is why this is a note rather than
a row in the table above.

---

## Five findings from the analysis of `main` at `2470c335` (3 Opengrep, 1 Trivy, 1 ESLint), and a sixth

The five are selected findings, not everything open at that commit. Four are false positives. Three of them are
suppressed by a comment on the line above the call:

| Rule | Site | Reason |
|---|---|---|
| `go_sql_rule-concat-sqli` | `infra/migrations/postgres/migrate_relay_fence_checker_integration_test.go:62` | The agents insert is a literal with `$1`–`$4`. The tainted value is `orgID`, from `"Org "+slug`, bound as `$1`. |
| `go_sql_rule-concat-sqli` | `packages/idempotency/ledger_postgres_integration_test.go:69` | The agents insert is a literal with `$1`–`$3`. The tainted value, `"ledger-it-agent-"+suffix`, is bound as `$3`. |
| `dangerous-subprocess-use-audit` | `infra/scripts/check-license-map.py:51` | Fires because argv starts with a variable. That variable is the `git` path from `shutil.which`; the other arguments are literals, there is no shell, and no file content reaches argv. |

Opengrep 2.1.0, the version Codacy's wrapper pins, reports all three without the comments, none with them, and all three
again when the comment names another rule. Codacy's own status is confirmed only by its next analysis of `main`.

What would change the answer: a value formatted into one of the Go statements instead of bound, or an argv element other
than the resolved `git` path that is not a literal.

The fourth, `xss/no-mixed-html` in `site/app/components/BenchmarkGraphModal.vue`, took the type name `HTMLElement` in a
cast for markup. It is removed by a type-only change rather than a comment, because the site's own ESLint does not load
that plugin and a disable directive that names the rule would fail the site's lint. The identical finding at
`site/app/components/DiagramViewer.vue:137` is unchanged and still open.

The fifth was real and is **fixed at the cause**: `.github/tools/go.mod` declared Go 1.26.9, which CVE-2026-111943
affects, and now declares the root `go.mod` version.

The sixth is another `go_sql_rule-concat-sqli` false positive, at
`infra/migrations/postgres/migrate_relay_fence_checker_integration_test.go:92`, suppressed the same way. The statement is
the constant `relayFenceCall` with `$1`–`$3`, and every value is bound. It is not one of the five because Codacy did not
list it on `main`: it appeared in the analysis of the pull request that suppressed the call at line 62 of that file.
