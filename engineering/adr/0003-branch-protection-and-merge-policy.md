---
title: "ADR-0003: Branch protection and merge policy"
description: "Architecture decision record 0003."
adrId: "0003"
status: "Accepted"
date: "2026-05-30"
authors: "IBEX Harness team"
---

::decision-banner{status="Accepted" date="2026-05-30" id="0003"}
::

# ADR-0003: Branch protection and merge policy

- **Status:** Accepted
- **Date:** 2026-05-30
- **Authors:** IBEX Harness team

> **Revision note (2026-12-28):** By operator decision, `required_status_checks.strict` is now `false` on live
> `main` and in `.github/branch-protection-main.json`. PRs may merge on required-check results from an older base
> instead of requiring the branch to be up to date; GitHub still refuses a merge with conflicts. Every required
> status context is still required. `required_linear_history`, conversation resolution, and `enforce_admins` are
> unchanged. Rebasing before merge remains encouraged practice, not an enforced gate. This supersedes only the
> "Require branches up to date" row below; the rest of this ADR stands.

## Context

Foundation bootstrap ([ADR-0002](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0002-repo-foundation-bootstrap.md)) added CI (repo guards, markdownlint, gitleaks) but `main` remained unprotected. Direct pushes were still possible. GitHub branch protection requires **stable status check context names**; job display names were normalized to `repo-guards`, `markdownlint`, and `gitleaks`.

The repository is maintained solo today but must scale to team review without re-architecting policy.

## Decision

### Stable required status checks

| CI job id | Status check context (branch protection) |
|-----------|---------------------------------------------|
| `repo-guards` | `repo-guards` |
| `markdown` | `markdownlint` |
| `secrets` | `gitleaks` |
| `analyze` (codeql.yml) | `CodeQL` |
| `trivy` | `trivy` |
| `osv-scan` | `osv-scan` |
| `semgrep` (semgrep.yml) | `semgrep` |
| `golangci-lint` | `golangci-lint` |
| `bandit` | `bandit` |
| `hadolint` | `hadolint` |

See [ADR-0008](https://github.com/Rick1330/ibex-harness/blob/main/engineering/adr/0008-security-ci-gates.md) for failure thresholds and non-gated workflows (`scorecard`, `sbom`).

### Solo mode (active now)

Apply to branch `main` after the governance PR merges:

| Setting | Value |
|---------|--------|
| Require pull request before merge | Yes |
| Required approving review count | **0** (author cannot self-approve on GitHub) |
| Require CODEOWNERS review | No |
| Required status checks | `repo-guards`, `markdownlint`, `gitleaks`, `CodeQL`, `trivy`, `osv-scan`, `semgrep`, `golangci-lint`, `bandit`, `hadolint` |
| Require branches up to date | No (`strict: false`, 2026-12-28 operator decision) |
| Require conversation resolution | Yes |
| Allow force pushes | No |
| Allow branch deletion | No |
| Include administrators | Yes (`enforce_admins: true`) |

**Rationale for zero approvals:** Requiring ≥1 approval blocks a solo maintainer from merging their own PRs. Self-review happens in the PR description and checklist until additional reviewers exist.

**Rationale for `enforce_admins: true`:** Avoids a bypass habit; hotfixes use `hotfix/*` + PR like any other change.

### Team mode (upgrade later)

When multiple reviewers exist:

| Setting | Value |
|---------|--------|
| Required approving review count | 1 (docs/chore) / 2 (features) per [DEVELOPMENT_GUIDE.md](https://github.com/Rick1330/ibex-harness/blob/main/engineering/DEVELOPMENT_GUIDE.md) §7.3 |
| Require CODEOWNERS review | Yes |
| Dismiss stale reviews on push | Yes |
| Required status checks | Unchanged (`repo-guards`, `markdownlint`, `gitleaks`) |
| Other solo settings | Unchanged |

Split approval rules by path or label may require GitHub **rulesets** in a follow-up ADR.

### Governance files

- [.github/CODEOWNERS](https://github.com/Rick1330/ibex-harness/tree/main/.github/CODEOWNERS) — default `* @Rick1330`
- [CONTRIBUTING.md](https://github.com/Rick1330/ibex-harness/blob/main/CONTRIBUTING.md) — PR workflow and local checks
- [.github/SECURITY.md](https://github.com/Rick1330/ibex-harness/tree/main/.github/security) — vulnerability reporting pointer

## Consequences

### Positive

- `main` stays releasable; all changes are traceable via PRs.
- CI check names are stable for branch protection configuration.
- Clear upgrade path to team-scale review.

### Negative

- Solo workflow adds PR overhead vs direct push (intentional).
- Branch protection must be applied on GitHub after merge (not encoded in git).

## Apply branch protection (GitHub)

After merge, register check names on a PR, then apply via Settings → Branches or:

```bash
gh api --method PUT \
  repos/Rick1330/ibex-harness/branches/main/protection \
  --input .github/branch-protection-main.json
```

Payload: [.github/branch-protection-main.json](https://github.com/Rick1330/ibex-harness/blob/main/.github/branch-protection-main.json) (solo mode: PR required, 0 approvals, security CI checks per ADR-0008, `enforce_admins: true`, `strict: false` so branches are not required up to date).

## References

- [CONTRIBUTING.md](https://github.com/Rick1330/ibex-harness/blob/main/CONTRIBUTING.md)
- [DEVELOPMENT_GUIDE.md](https://github.com/Rick1330/ibex-harness/blob/main/engineering/DEVELOPMENT_GUIDE.md) §6.3, §7
- [.github/workflows/ci.yml](https://github.com/Rick1330/ibex-harness/blob/main/.github/workflows/ci.yml)
