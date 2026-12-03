# Contributing to IBEX Harness

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). By participating, you agree to uphold it.

Thank you for contributing. This repository is a production-grade, security-sensitive monorepo. Please read this guide before opening a pull request.

## First setup

From a fresh checkout, use the repository-supported setup path:

```bash
make setup
make check-tools
```

Podman and restricted sandboxes are supported with:

```bash
IBEX_RUNTIME=podman IBEX_NETWORK=host make setup
```

Run `make env-doctor` when ports, container networking, or injected `OTEL_*` variables make the environment behave unexpectedly. See [engineering/TOOLCHAIN.md](engineering/TOOLCHAIN.md) for the manifest and runtime details.

## PR-only workflow

**Direct pushes to `main` are not allowed** once branch protection is enabled.

1. **Open a tracker issue** using a repo template ([feature request](.github/ISSUE_TEMPLATE/feature_request.md) or [bug report](.github/ISSUE_TEMPLATE/bug_report.md)). Fill every section.
2. Create a feature branch from `main`.
3. Make your changes.
4. Open a pull request against `main` using [.github/pull_request_template.md](.github/pull_request_template.md).
5. In the PR body, include a close keyword: `Closes #123` (or `Fixes` / `Resolves`). Merging the PR **closes the issue**.
6. In the issue body or a comment, reference the PR: `Implementation PR: #456` so the link is bidirectional.
7. Ensure all required CI checks pass.
8. Merge via GitHub (squash or merge commit per repo settings).

CI enforces this contract in `repo-guards` ([`.github/scripts/check-pr-tracking.sh`](.github/scripts/check-pr-tracking.sh)). Dependabot and GitHub Actions automation PRs are exempt.

Emergency fixes use a short-lived `hotfix/*` branch and the same PR process—no direct commits to `main`.

## Branch naming

Use the conventions in [engineering/DEVELOPMENT_GUIDE.md](engineering/DEVELOPMENT_GUIDE.md) §6.1:

- `feature/IBEX-1234-short-description`
- `fix/IBEX-1234-short-description`
- `chore/IBEX-1234-short-description`
- `security/IBEX-1234-short-description`
- `refactor/IBEX-1234-short-description`
- `perf/IBEX-1234-short-description`

One branch should represent one coherent unit of change.

## Commit messages

Use clear, imperative summaries. Preferred format:

```text
type(scope): short description

Optional body with rationale, breaking changes, or ops notes.
```

Examples: `feat(proxy): add request ID middleware`, `docs(adr): add branch protection policy`, `fix(ci): stabilize gitleaks scan`.

Align with [engineering/CODING_STANDARDS.md](engineering/CODING_STANDARDS.md) where language-specific rules apply.

## Developer Certificate of Origin (DCO)

Every commit must include a **Signed-off-by** line asserting you have the right to contribute under the project license ([Apache-2.0](LICENSE)). This satisfies [Developer Certificate of Origin](https://developercertificate.org/) requirements (OpenSSF OSPS-LE-01.01).

Add to each commit message:

```text
Signed-off-by: Your Name <your.email@example.com>
```

Use the same name and email as your Git author. For squash merges, ensure the final commit includes `Signed-off-by` (GitHub preserves it from the PR branch when present on commits).

CI enforces sign-off on pull requests via the `repo-guards` job ([`.github/scripts/check-dco-signoff.sh`](.github/scripts/check-dco-signoff.sh)). Automation commits from `github-actions[bot]`, `dependabot[bot]`, and `ibex-harness-benchmark[bot]` are exempt. Release-please commits must include `Signed-off-by` via [`version-release.config.json`](version-release.config.json) `signoff`.

**What the gate checks, and what it does not.** CI verifies that a `Signed-off-by` trailer is
present on each non-bot commit in the pull request. It does not compare the sign-off identity
to the commit author, and it inspects the branch commits rather than the squash commit GitHub
creates, so a sign-off can be present on every branch commit and absent from the commit that
lands on `main`. The second case has happened here once. Reviewers must read the commit message GitHub will use -- the
merge box's squash-message field, which is editable before the merge -- and confirm the
trailer is there; the gate cannot see it for them.

### DCO FAQ

**I forgot to sign off my most recent commit. How do I fix it?**

If the commit is unpushed (or lives only on your own topic branch), amend it to add the trailer—no need to recreate the commit:

```bash
# Add Signed-off-by to the latest commit, keeping its message unchanged
git commit --amend --signoff --no-edit

# Update your topic branch (only your own branch—never main)
git push --force-with-lease
```

**Force-push is only ever appropriate on your own topic branch.** **Never** force-push `main` or any protected branch.

**My sign-off keeps getting rejected. What should I check?**

The CI check (`repo-guards`) requires a `Signed-off-by:` trailer on every non-bot commit — a missing trailer is what it rejects. Independently of CI, the DCO convention is that the trailer's name and email match your Git `user.name` and `user.email`, which is exactly what `git commit --signoff` writes. Confirm them with `git config user.name` and `git config user.email`, then re-run the amend above.

## Reporting defects

Use the public issue tracker for non-security bugs:

1. Open [New issue → Bug report](https://github.com/Rick1330/ibex-harness/issues/new?template=bug_report.md).
2. Include reproduction steps, expected vs actual behavior, and environment (OS, Go/Node versions, compose stack).
3. Redact tokens, passwords, and org identifiers from logs and screenshots.

See also [.github/SUPPORT.md](.github/SUPPORT.md). **Do not** use public issues for security vulnerabilities — follow [.github/SECURITY.md](.github/SECURITY.md).

## Automated PR review (Copilot)

**GitHub Copilot** (`copilot-pull-request-reviewer`) may comment on pull requests. Treat Copilot feedback as **advisory** only:

- Triage each comment: fix, track in an issue, or reply and dismiss with rationale.
- Copilot does **not** satisfy merge requirements and is not a required status check.

Repository hints for Copilot: [.github/instructions/ibex-harness.instructions.md](.github/instructions/ibex-harness.instructions.md).

## Required CI checks

Every PR must pass these **branch protection** status checks (stable gate names; see [ADR-0008](engineering/adr/0008-security-ci-gates.md)):

| Check | Purpose |
|-------|---------|
| `ci-gate-repo` | Fast repo checks: layout, shellcheck, markdownlint, compose (when infra changes), go-mod-tidy/license (when Go changes) |
| `ci-gate-go` | Go/proto lint, tests, smokes, coverage, govulncheck (auto-passes when no Go changes) |
| `ci-gate-python` | Python unit, contract, coverage, and path-filtered integration checks for changed services (auto-passes when no Python service changes) |
| `ci-gate-site` | Public site build, lint, typecheck, claims, links, redirects, and browser checks (auto-passes when no site changes) |
| `ci-gate-security` | Trivy, OSV, bandit, hadolint (auto-passes when no Go/site/deps changes) |
| `ci-gate-semgrep` | IBEX Semgrep rules (auto-passes when no Go/site changes) |
| `gitleaks` | Secret scan (always runs) |
| `semantic-pr-title` | Conventional PR title format |

Path-filtered jobs (Go smokes, `site-build`, `trivy`, etc.) may be **skipped** on docs-only or single-area PRs; gate jobs still run and pass. Cross-cutting changes (`.github/workflows/**`, lockfiles) trigger every PR-gated job; the main/nightly-only jobs still skip on PRs.

**PR vs full matrix.** PRs run the fast, path-filtered checks for the areas they touch: unit, contract, coverage, changed-area integration, and security scans. The full-stack and rare checks run on every push to `main` and on the nightly schedule (03:00 UTC): `go-fuzz`, `e2e-smoke-p3-memory`, `e2e-smoke-p35`, `verify-phase25`, `memory-security-integration`, `security-integration-p35`, `worker-integration`, `relay-integration`, `mcp-operator-integration`, and `idempotency-conformance`. To run the full matrix on a branch, use **Actions → CI → Run workflow** with `force_full=true`.

**Also run on many PRs (not merge-blocking):** `CodeQL`, `semgrep`, `dependency-review` (deps/lockfile PRs), individual job names under gates.

**Not required for merge (informational / supply chain):** `scorecard`, `sbom` (Grype), `label-pr`.

## Fork pull request workflows

PRs from **forks** use the `pull_request` event. GitHub may show **“Workflows awaiting approval”** before CI runs. This is a repository security control, not a failure in your branch.

| Policy (repo setting) | Who needs maintainer approval |
| --- | --- |
| `first_time_contributors_new_to_github` | **Current** — only GitHub accounts with no prior contribution history |
| `first_time_contributors` | First PR to this repository from a given GitHub user |
| `all_external_contributors` | Every fork PR (slowest; avoid) |

**Contributors:** After a maintainer approves workflows once, later PRs from the same account usually run automatically. Use **rebase** (`git rebase upstream/main`) instead of GitHub’s **Update branch** button when `main` moves ahead — see § Developer Certificate of Origin (DCO FAQ).

**Maintainers:** On a fork PR, open the merge box → **Approve workflows to run** (or run `gh api --method POST repos/Rick1330/ibex-harness/actions/runs/<run_id>/approve` per workflow). Re-approve only when `.github/workflows/**` changes on a first-time contributor PR — inspect workflow diffs before approving.

Re-apply the policy after org migration or repo transfer:

```bash
bash .github/scripts/configure-fork-pr-ci-policy.sh Rick1330/ibex-harness first_time_contributors_new_to_github
```

`pull_request_target` workflows (`label-pr`) run without approval; they use read-only base-branch context. `semantic-pr-title` runs on `pull_request`, so on a first-time contributor's fork PR it waits for the same workflow approval as any other `pull_request` workflow, and its title failure is reported only after approval.

## PR labels (auto-labeler)

On every PR, [`.github/workflows/labeler.yml`](.github/workflows/labeler.yml) applies labels from [`.github/labeler.yml`](.github/labeler.yml):

| Label | When applied |
|-------|----------------|
| `area/go` | `services/**`, `packages/**`, `go.mod`, `go.sum` |
| `area/web` | `site/**` |
| `area/ci` | `.github/**` |
| `area/benchmarks` | `benchmarks/**`, `site/public/benchmarks/**` |
| `area/docs` | `**/*.md`, `**/*.mdx` |
| `area/infra` | `infra/**`, `osv-scanner.toml` |
| `dependencies` | `go.mod`, `go.sum`, `pnpm-lock.yaml` |

Removed paths drop stale labels (`sync-labels: true`). Labels are informational for reviewers and release notes—not merge gates.

Label colors and descriptions are defined in [`.github/labels.json`](.github/labels.json). Sync to GitHub with:

```bash
bash .github/scripts/sync-github-labels.sh
```

## Local validation (before pushing)

From the repository root:

```bash
# Markdown (matches CI markdownlint job; config is .markdownlint-cli2.jsonc)
npx --yes markdownlint-cli2

# Repo layout guard (matches CI repo-guards job)
bash .github/scripts/check-repo-layout.sh

# Secrets (optional; CI always runs gitleaks)
gitleaks detect --source . --config .gitleaks.toml --redact

# Go lint (buf generate first for auth)
cd packages/proto && buf generate && cd ../..
golangci-lint run ./services/auth/... ./services/proxy/...

# IBEX custom Semgrep rules
semgrep --config .semgrep/rules/ --error .

# Dockerfiles (requires Docker)
find . -name 'Dockerfile*' -not -path './.git/*' -exec docker run --rm -i -v "${PWD}:/workdir" -w /workdir hadolint/hadolint:v2.12.0 hadolint -f tty --config .hadolint.yaml {} \;

# Filesystem CVE scan (install trivy CLI)
trivy fs --severity CRITICAL,HIGH --ignore-unfixed .

# Dependency CVE scan (install osv-scanner CLI)
osv-scanner --recursive .

# SBOM + Grype (install syft and grype CLI; CI uploads table/JSON artifacts only—not Code Scanning SARIF)
syft . -o spdx-json > sbom.spdx.json
grype sbom:sbom.spdx.json --fail-on critical

# Validate workflow YAML
python3 -c "import yaml; import pathlib; [yaml.safe_load(p.read_text()) for p in pathlib.Path('.github/workflows').glob('*.yml')]"

# Coverage (requires Postgres for merged profile; matches CI coverage job)
make compose-test-up
POSTGRES_TEST_DSN=postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable make coverage-report

# Public site checks (build is required before link, redirect, and browser checks)
pnpm site:typecheck
pnpm site:lint
pnpm site:build
pnpm site:check
pnpm --filter site exec playwright install chromium
pnpm --filter site test:e2e

# Public site smoke (production default; override with IBEX_SITE_URL)
make verify-phase15
# IBEX_SITE_URL=http://localhost:3000 make verify-phase15   # local production preview

# Cross-service verification gate (packages + Python; add IBEX_VERIFY_PHASE25_E2E=1 for live multi-service)
make verify-phase25
make coverage-gate
```

CI/security config changes: follow [AGENTS.md](AGENTS.md) and [engineering/SECURITY.md](engineering/SECURITY.md).

## Good first issues

Want a small first contribution? Look for issues labeled [**good first issue**](https://github.com/Rick1330/ibex-harness/labels/good%20first%20issue) or [**help wanted**](https://github.com/Rick1330/ibex-harness/labels/help%20wanted).

Typical starter work: docs typos, markdown/examples, small test additions, CONTRIBUTING clarifications. Follow the PR-only workflow and DCO sign-off above.

## Testing policy

IBEX Harness requires automated tests for behavior changes. This satisfies our [OpenSSF Best Practices](engineering/OPENSSF_BEST_PRACTICES.md) enrollment and is enforced in review.

**Policy:** When you add or materially change production behavior (handlers, stores, auth, proxy routing, security boundaries), add or extend tests in the same PR. Prefer the test pyramid in [engineering/TESTING_STRATEGY.md](engineering/TESTING_STRATEGY.md): unit tests for logic, integration tests for DB/Redis contracts, E2E only for user journeys.

**Bugfixes:** At least half of production bugfix PRs must include a regression test ([TESTING_STRATEGY.md §11.1](engineering/TESTING_STRATEGY.md#111-regression-tests-on-bugfixes)).

**How to run tests locally:**

```bash
# Go unit tests (core packages — same scope as CI unit coverage)
go test ./packages/... ./services/auth/... ./services/proxy/...

# Integration tests (Postgres required; includes infra/migrations when tagged)
make compose-test-up
go test -tags=integration ./packages/... ./services/auth/... ./services/proxy/... ./infra/migrations/postgres/...

# Coverage gate (matches CI)
POSTGRES_TEST_DSN=postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable make coverage-report
```

CI runs tests on every PR via [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (`ci-gate-go` always runs; path-filtered Go jobs run when the detector sets `run_go`). Full-stack E2E, fuzz, and cross-service integration run on `main` and on the nightly schedule. The PR template **Testing** section must list what you ran.

## Linting and static analysis

We treat compiler and linter warnings as defects. Merge-blocking and advisory tools:

| Tool | Scope | CI |
| --- | --- | --- |
| `golangci-lint` | Go services and packages | `ci-gate-go` |
| `buf lint` | Protobuf | `ci-gate-go` |
| Semgrep (`.semgrep/rules/`) | Custom security rules | `ci-gate-semgrep` / PR |
| CodeQL | Go, Python, JavaScript | [`codeql.yml`](.github/workflows/codeql.yml) |
| `ruff` / `bandit` | Python (when present) | `ci-gate-security` |
| ESLint / TypeScript | Dashboard and site | `ci-gate-site` |
| `markdownlint-cli2` | Handwritten `*.md` / `*.mdc` (see exclusions below) | `ci-gate-repo` |
| `govulncheck`, Trivy, OSV | Dependencies | `ci-gate-go` / `ci-gate-security` |

**Policy:** New code must not introduce linter errors. Fix warnings or document false positives in code; do not disable rules without an ADR or security review.

### Generated markdown exclusions

Machine-generated markdown is excluded from `markdownlint-cli2` via [`.markdownlint-cli2.jsonc`](.markdownlint-cli2.jsonc) `ignores` — not by hand-editing each release or bot PR. Today that includes root `CHANGELOG.md` (version release pipeline). Handwritten docs must still pass lint locally and in CI.

Dynamic analysis: Go race detector (`go test -race`) and fuzz smoke (`FuzzParseChatCompletionRequest`) run in CI when `run_go` is true. See [ADR-0008](engineering/adr/0008-security-ci-gates.md).

**CodeQL (one-time, repo admin):** Disable GitHub **Default** CodeQL setup so the advanced [`.github/workflows/codeql.yml`](.github/workflows/codeql.yml) can upload SARIF (Settings → Code security → Code scanning → CodeQL → use Advanced / disable Default).

**Never commit personal access tokens** in chat, issues, or repository secrets; CI uses the built-in `GITHUB_TOKEN` only.

## Pull request template

Use [.github/pull_request_template.md](.github/pull_request_template.md). Include **Tracking issue** (`Closes #N`), What/Why, How, Testing, Security, and Docs sections per [engineering/DEVELOPMENT_GUIDE.md](engineering/DEVELOPMENT_GUIDE.md) §7. The linked issue must reference the PR (`Implementation PR: #…`) so CI can verify bidirectional tracking.

## Code ownership

Default reviewer routing is defined in [.github/CODEOWNERS](.github/CODEOWNERS).

## Security

See [.github/SECURITY.md](.github/SECURITY.md) for vulnerability reporting.

## Further reading

- [engineering/GOVERNANCE.md](engineering/GOVERNANCE.md) — maintainers, roles, access review
- [engineering/DEVELOPMENT_GUIDE.md](engineering/DEVELOPMENT_GUIDE.md) — branching, PRs, CI expectations
- [engineering/CODING_STANDARDS.md](engineering/CODING_STANDARDS.md) — style and quality bar
- [engineering/adr/0003-branch-protection-and-merge-policy.md](engineering/adr/0003-branch-protection-and-merge-policy.md) — branch protection policy
- [engineering/adr/0008-security-ci-gates.md](engineering/adr/0008-security-ci-gates.md) — security scanning CI gates
