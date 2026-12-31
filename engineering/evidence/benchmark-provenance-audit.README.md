# Benchmark provenance derivation audit (v1)

`benchmarks/scripts/audit_benchmark_provenance.py` is an offline, read-only audit of the five
published benchmark artifacts: it records what provenance the repository can derive from git
history for each of the 153 runs and what is still missing. It does not edit artifacts.

**Prerequisite: full git history.** The audit reads historical commit objects and fails closed on a
shallow clone (`git rev-parse --is-shallow-repository` must be `false`). Fetch full history first, for
example `git fetch --unshallow` or a full clone; never write evidence from a shallow checkout.

```bash
python3 benchmarks/scripts/audit_benchmark_provenance.py
python3 benchmarks/scripts/audit_benchmark_provenance.py --check
PYTHONPATH=benchmarks/scripts python3 -m unittest benchmarks/scripts/test_audit_benchmark_provenance.py
```

Output is deterministic JSON (`engineering/evidence/benchmark-provenance-audit.v1.json`): sorted
keys, fixed indentation, no generated timestamp. `--check` fails if the committed file is stale.
The script reuses `check_reproducibility.py`'s `ARTIFACT_KINDS` / `SHA_RE` / `PUBLISHED_DIR`
instead of duplicating the artifact-kind registry.

Both `--check` and the unit tests run in the CI `repo-guards` job (which checks out full git
history) and in `make repo-guards`; both are stdlib-only. Keep the committed evidence file current
when a change alters the derived audit, or the guard fails.

Summary at this tree:
- 5 artifacts, 153 runs, 2 recorded, 151 unrecorded, `newly_recorded` = 0.
- 152 run commits exist in git; 1 proxy run names a commit absent from the repository.
- 50 runs are on corpus-registered kinds (`hnsw` 29, `gold_v1` 21); 49 corpus identities derive
  from files at the run's commit (28 `hnsw`, 21 `gold_v1`). One old `hnsw` run predates
  `synth.py`/`corpus.py` and is recorded `unavailable`.
- 103 runs are on corpus-less kinds (proxy, extraction-quality, write-pipeline), reporting
  `registered_corpus_identity` in `missing_for_recorded`.
- `missing_for_recorded` includes `run_url` when the run has no URL, and operational git
  failures (timeouts, spawn errors, shallow repositories) fail the audit instead of being
  recorded as absent commits; malformed `runs` fields are rejected.

Each run records `index`, `sha`, `short_sha`, `recorded`, `run_url`, `run_timestamp`,
`git_commit_present`, `git_commit_timestamp`, `derived_corpus_identity` (`status`,
`corpus_hash`, `corpus_manifest`, `reason`), and `missing_for_recorded`.

Why zero runs were promoted to recorded: provenance is not fabricated. Corpus identity can be
derived from git blobs, but runner identity (`runner_cpu_model`, `runner_cpu_count`,
`runner_ram_mib`), clean-tree state (`dirty`), and working-tree `corpus_status` cannot be
reconstructed from history. Corpus-less artifacts also have no registered corpus identity, so
all 151 unrecorded runs stay `recorded: false` with those fields listed as missing. The
published artifact count remains 5 (decision 5 unchanged); no v2 number is published here.
