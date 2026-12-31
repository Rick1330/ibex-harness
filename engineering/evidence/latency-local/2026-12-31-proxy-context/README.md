# Local latency harness evidence — proxy percentiles and in-process context assembly

Raw local measurement evidence for matrix rows **P1-52**, **GAP-004**, and **RQ8**. This is local,
single-host harness output. It is **not** a hosted SLO, not a published headline/p99 number, and not a
change to any Go benchmark gate threshold, metric, tolerance, or parser.

## Scope

| | |
|---|---|
| Date | 2026-12-31 |
| Repository base | `origin/main` `2bd4a0f2fcf0c78323a0f36920546d51d0062273` |
| Branch / tree state | `feat/v1-rq3-b-phase1-latency`; harness and evidence files are **uncommitted working-tree additions** in this PR (no commit recorded here) |
| Host OS / kernel | Ubuntu 26.04.1 LTS; `Linux 7.0.0-48-generic` |
| CPU | Intel(R) Core(TM) Ultra 7 155H; 22 logical CPUs (`nproc`) |
| Memory | 14,963 MiB total; 7,764 MiB available at report time (`free -m`); each context JSON records its own `captured_at` and `mem_available_mb` |
| Toolchain | `go version go1.27.4 linux/amd64`; context venv Python 3.12.14; harness invoked with `services/context/.venv/bin/python` (host `python3` 3.14.4) |

## Harnesses added in this PR

- `benchmarks/go/proxy_overhead_test.go` — adds `BenchmarkProxyOverheadPercentiles`, which reuses
  `newWarmStages` and the same four warm stages as `BenchmarkProxyOverhead` (auth LRU hit, rate-limit
  check, directive Redis hit, prompt injection), records each iteration's duration in a preallocated
  `[]time.Duration`, and reports nearest-rank `p50`, `p95`, `p99`, `mean`, `min`, `max` via
  `b.ReportMetric`. It skips locally unless `IBEX_RUN_LOCAL_PERCENTILES=1`, so CI's
  `go test ./benchmarks/go -bench=.` does not publish a percentile metric line.
  `BenchmarkProxyOverhead`, `go_bench_parser.py`, `go_bench_gate.py`, and the
  metrics/thresholds/tolerance are unchanged. The nearest-rank helper
  `nearestRankDuration` has unit tests in `benchmarks/go/proxy_percentile_test.go`.
- `benchmarks/context/assemble_inprocess.py` — runs `ContextAssembler.assemble` directly on an
  asyncio event loop with fixed in-memory directive/memory stubs and fixed messages; no gRPC
  server, network, database, or Redis. CLI: `--warmup`, `--samples`, `--json`, `--enforce` (off by
  default). It reports nearest-rank `p50`/`p95`/`p99`/mean/min/max in ms plus an L0 degradation
  check. Assembler, settings, and request construction and warmup are outside the timed region;
  each sample times only `await ContextAssembler.assemble(request)`, including stub event-loop
  scheduling and formatter nonce generation. Runtime provenance records `captured_at` (UTC ISO),
  `cpu_model`, `mem_total_mb`, and `mem_available_mb`. Shape/percentile tests are in
  `benchmarks/scripts/test_context_assembly_artifact.py`.

## Workload / fixture description

- **Proxy percentiles:** warm stages built by `newWarmStages` with `miniredis` fixtures for the
  rate limiter and directive resolver, fixed auth upstream, fixed messages; 2000 samples per run,
  5 runs (`-count=5`), one warmup call before timing. This exercises the four Go stage functions
  in-process; it is not the full HTTP proxy chain and not the k6 full-chat profile.
- **Context in-process:** deterministic fixed org/agent UUIDs, `gpt-4o-mini`, one fixed hot memory
  hit, one fixed cold memory hit, one fixed directive payload, one fixed user message; warmup 100
  calls, then 2000 timed calls per run; 4 runs (`run1`–`run3` plus one extra identical run). Every
  result was `L0`. Timing scope is only `await ContextAssembler.assemble(request)`; assembler,
  settings, and request construction and warmup are outside the timed region.

## Exact commands

Proxy harness tests and benchmark:

```sh
go test ./benchmarks/go/...
IBEX_RUN_LOCAL_PERCENTILES=1 go test ./benchmarks/go -run=^$ -bench='^BenchmarkProxyOverheadPercentiles$' -benchmem -benchtime=2000x -count=5
python3 benchmarks/scripts/test_go_bench_gate.py
```

Context harness test and runs:

```sh
services/context/.venv/bin/python -m pytest -q benchmarks/scripts/test_context_assembly_artifact.py
services/context/.venv/bin/python benchmarks/context/assemble_inprocess.py --warmup 100 --samples 2000 --json engineering/evidence/latency-local/2026-12-31-proxy-context/context-inprocess-run1.json
services/context/.venv/bin/python benchmarks/context/assemble_inprocess.py --warmup 100 --samples 2000 --json engineering/evidence/latency-local/2026-12-31-proxy-context/context-inprocess-run2.json
services/context/.venv/bin/python benchmarks/context/assemble_inprocess.py --warmup 100 --samples 2000 --json engineering/evidence/latency-local/2026-12-31-proxy-context/context-inprocess-run3.json
services/context/.venv/bin/python benchmarks/context/assemble_inprocess.py --warmup 100 --samples 2000 --json engineering/evidence/latency-local/2026-12-31-proxy-context/context-inprocess.json
```

## Observed raw results

Raw proxy stdout: [`proxy-percentiles.txt`](proxy-percentiles.txt). Raw context JSON:
[`context-inprocess-run1.json`](context-inprocess-run1.json),
[`context-inprocess-run2.json`](context-inprocess-run2.json),
[`context-inprocess-run3.json`](context-inprocess-run3.json), and the extra run
[`context-inprocess.json`](context-inprocess.json). Each context JSON records its own
`captured_at`, `cpu_model`, `mem_total_mb`, and `mem_available_mb`.

### Proxy `BenchmarkProxyOverheadPercentiles` (ns, 2000 samples/run, 5 runs)

| Run | mean | min | p50 | p95 | p99 | max | B/op | allocs/op |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 649643 | 169492 | 383727 | 2421844 | 3610319 | 8760518 | 198338 | 856 |
| 2 | 357556 | 177463 | 256907 | 850511 | 1038517 | 1719308 | 198365 | 856 |
| 3 | 352772 | 173109 | 258249 | 844138 | 962950 | 2396901 | 198348 | 856 |
| 4 | 465476 | 175234 | 377917 | 915393 | 1069057 | 3622527 | 198357 | 856 |
| 5 | 316475 | 174443 | 238111 | 808813 | 1005743 | 2088155 | 198330 | 856 |

Across-run min / median / max (ns):

| Statistic | min | median | max |
|---|---:|---:|---:|
| mean | 316475 | 357556 | 649643 |
| min | 169492 | 174443 | 177463 |
| p50 | 238111 | 258249 | 383727 |
| p95 | 808813 | 850511 | 2421844 |
| p99 | 962950 | 1038517 | 3610319 |
| max | 1719308 | 2396901 | 8760518 |

### Context in-process `assemble` (ms, warmup 100, 2000 samples/run)

| Run | p50 | p95 | p99 | mean | min | max | degradation |
|---:|---:|---:|---:|---:|---:|---:|---|
| run1 | 0.373425 | 0.398215 | 0.435609 | 0.376380 | 0.356546 | 0.746545 | L0 |
| run2 | 0.376525 | 0.429811 | 1.066860 | 0.396521 | 0.358695 | 1.624103 | L0 |
| run3 | 0.377626 | 0.408939 | 0.446151 | 0.381872 | 0.355711 | 0.586192 | L0 |
| extra | 0.378187 | 0.405775 | 0.455062 | 0.381679 | 0.361376 | 0.694947 | L0 |

Across-run min / median / max (ms), over all four runs:

| Statistic | min | median | max |
|---|---:|---:|---:|
| p50 | 0.373425 | 0.377076 | 0.378187 |
| p95 | 0.398215 | 0.407357 | 0.429811 |
| p99 | 0.435609 | 0.450607 | 1.066860 |
| mean | 0.376380 | 0.381776 | 0.396521 |
| min | 0.355711 | 0.357621 | 0.361376 |
| max | 0.586192 | 0.720746 | 1.624103 |

The context median is the mean of the two middle values for the four runs; the proxy median is the
middle value of the five runs. Raw values are kept unmodified rather than choosing the best run.

## Method limits

- **Local, single-host, in-process only.** These are diagnostic harness runs, not hosted or
  production SLO measurements, and not a recent passing full-chat k6 p99 run. The published history
  still has no recent passing full-chat p99 run.
- **Targets are not ratified by these runs.** Context-assembly 50 ms p95 / 100 ms p99 remain
  unratified targets; `--enforce` is off by default and no latency gate is added.
- **Go gate unchanged.** The PR-time Go benchmark gate remains mean-based (`ns/op`) over
  `BenchmarkProxyOverhead` and `BenchmarkProxyChatOverhead`; this percentile benchmark is separate
  local evidence and does not alter gate metrics, thresholds, tolerance, parser, or baseline pins.
  The gate parser accepts only exact gate benchmarks (`^BenchmarkProxyOverhead$` /
  `^BenchmarkProxyChatOverhead$`), and `BenchmarkProxyOverheadPercentiles` skips unless
  `IBEX_RUN_LOCAL_PERCENTILES=1`, so its custom metrics are local evidence and are not gate input.
- **No published number.** Per owner decision 5, no headline/p99 number is claimed or published, and
  nothing is added under `site/public/benchmarks` or `benchmarks/data-schema/baseline.json`.
- **Statuses unchanged.** GAP-004 and P1-52 remain open; this evidence records measurement harness
  output only and promotes no claim.
