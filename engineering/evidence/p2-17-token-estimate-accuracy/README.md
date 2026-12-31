# P2-17 OpenAI-family token-estimate accuracy (partial evidence)

> **Status: partial evidence for P2-17; P2-17 remains `open/partial`.** This study covers only the
> `services/context` `o200k_base` and `cl100k_base` heuristics against the repository's existing
> offline exact Go tokenizer. Claude counts are explicitly outside this slice; the proxy and
> worker budget-admission heuristics are measured and pinned (not resolved) below and their
> width stays an owner decision. No universal error bound is claimed beyond this finite
> deterministic corpus.

## Scope and method

`services/context/app/estimate.py` estimates OpenAI-family budgets with `chars_div_4`
(`ceil(len(text) / 4)`), while the capability catalog configures a family safety buffer as a
fraction of the model context window (`services/context/app/data/model_capabilities.v1.json`). This
study introduces a deterministic synthetic corpus with five categories and records exact token
counts from the existing offline `packages/tokenizer` local registry (`tiktoken-go`, bundled BPE
assets; `o200k_base` and `cl100k_base` only). No tokenizer dependency, remote call, secret, or
tokenizer service is added.

The committed corpus artifact is `corpus.v1.json` (14 vectors, 5 categories). Its exact counts were
produced by the repository's exact Go tokenizer backends (the generator fails closed if either
family reports `IsEstimate() == true`). Categories covered:

| Category | Sample lengths (characters / bytes) | Exact counts (`o200k_base` / `cl100k_base`) |
|---|---|---|
| `ascii_prose` | 109, 1,090, 10,900 / same | 21, 201, 2,001 / 21, 201, 2,001 |
| `code_json_punctuation` | 125, 1,250, 6,250 / same | 43, 430, 2,150 / 41, 410, 2,050 |
| `cjk_non_ascii` | 88, 440, 880 chars (250, 1,250, 2,500 bytes) | 66, 330, 660 / 97, 485, 970 |
| `emoji` | 23, 115, 230 chars (76, 380, 760 bytes) | 33, 165, 330 / 51, 255, 510 |
| `long_near_window` | 47,960 and 102,351 chars (repeated prose, near the 16,385-token window and tokenizer input cap) | 8,801; 18,781 / 8,801; 18,781 |

Provenance recorded in `corpus.v1.json`:

- **Generator:** `packages/tokenizer/scripts/export_estimate_corpus`
- **Source commit (measured baseline):** `d906966b397adb01768f3719dc40cbb3d3bac2b7`
- **Canonical corpus SHA-256:** `30cfd4057130df4f838b92778cc8729c9fc829abc701bc00f36eb7dc4dc251dd`
  (content digest over every vector's id, category, unit, repeat, `char_count`, `byte_count`,
  and both `exact_tokens` in committed order; not the `sha256sum` of the JSON file bytes)
- **Sample count:** 14
- **Tokenizer source:** `packages/tokenizer` exact local tiktoken backends with offline bundled BPE
  assets (`o200k_base`, `cl100k_base`)

`source_commit` records the baseline `origin/main` revision the measurement was taken against; the
generator and tests are introduced by the candidate change, so reproduction runs from the change
tree with that baseline commit string.

## Reproduce

```bash
go run ./packages/tokenizer/scripts/export_estimate_corpus \
  -o engineering/evidence/p2-17-token-estimate-accuracy/corpus.v1.json \
  -source-commit d906966b397adb01768f3719dc40cbb3d3bac2b7
cd services/context && .venv/bin/pytest -q tests/test_estimate_accuracy.py
```

The Go regression test `go test ./packages/tokenizer/scripts/export_estimate_corpus/...` verifies
that the committed artifact matches a fresh generation from the current working tree using the
recorded baseline commit string; the generator itself is introduced by this change.

## Measured results

Error is `exact - estimate` (positive means undercount; negative means overestimate). The regression
test measures every vector against the current catalog policy and fails if the worst undercount
exceeds the configured safety buffer for any model using that family.

| Family | Estimate kind | Min signed error | Max signed error | Max absolute error | Worst undercount | Configured safety buffer | Verdict |
|---|---|---|---|---|---|---|---|
| `o200k_base` | `chars_div_4` | -6,807 | +587 (`code_json_l50` / `code_json_punctuation`) | 6,807 | 587 tokens | 2,560 tokens (`gpt-4o` / `gpt-4o-mini`: 128,000 × 0.02) | Covered (1,973-token headroom) |
| `cl100k_base` | `chars_div_4` | -6,807 | +750 (`cjk_l10` / `cjk_non_ascii`) | 6,807 | 750 tokens | Before: 327 tokens (`gpt-3.5-turbo`: 16,385 × 0.02); after: 819 tokens (× 0.05) | 2% buffer exceeded by 423 tokens; raised `safety_buffer_fraction` 0.02 → 0.05 (819 ≥ 750, 69-token headroom; `gpt-4-turbo` 128,000 × 0.05 = 6,400 covers 750) |

The long near-window prose vectors are overestimated (`-6,807` tokens at the 102,351-character
sample), so the measured risk is an undercount on dense code, CJK, and emoji content. For this
committed 14-vector corpus, the `cl100k_base` 0.02 buffer was insufficient, so the corpus-bounded
config change is `safety_buffer_fraction` `0.02` → `0.05` in
`packages/provider/scripts/export_capabilities/catalog.go`, with the generated
`services/context/app/data/model_capabilities.v1.json` refreshed.

## Measured limit and residual scope

This is a **finite deterministic corpus**, not a universal bound. The 0.05 `cl100k_base` buffer covers
the committed corpus only (819 ≥ 750 on the smallest 16,385-token model); it is not an evidence-
supported bound for longer dense inputs. With the configured buffers, an 11-repeat CJK sample
(968 characters / 2,750 bytes) undercounts `cl100k_base` by 825 tokens (> 819), and a 59-repeat CJK
sample (5,192 characters / 14,750 bytes) undercounts `o200k_base` by 2,596 tokens (> 2,560). Those
lengths are outside the committed corpus and show that larger dense prompts require a separate
estimator/tokenizer decision. The following remains outside this slice and keeps P2-17
`open/partial`:

- Claude measured error bound against Anthropic `count_tokens` or an equivalent ground-truth source
  (separate owner decision/credential path per ADR-0043).

The proxy budget-admission heuristic (`services/proxy/internal/http/budget_admission.go`) is
measured, not resolved: `services/proxy/internal/http/budget_admission_accuracy_test.go`
replays this corpus through `messageTokenHeuristic` (per-message content estimate
`max(runes, bytes/4)`; the separate per-message framing constant is not part of the measured
ratio) and pins the ratio against **each** tokenizer family. Over-reservation is bounded by the
prose and code shapes (up to 5.45x for long prose, 3.05x for code/JSON against `cl100k_base`,
2.91x against `o200k_base`). Under-reservation is real for dense non-ASCII: CJK is 0.907x of
`cl100k_base` (over-reserved 1.333x against `o200k_base`), and emoji is 0.451x of `cl100k_base`
(~55% low; 0.697x against `o200k_base`). Changing the heuristic changes durable hard-cap holds,
so the width and any buffer are an owner decision; the test fails if any family gets less
conservative than the recorded 0.450 undercount bound.

### Worker budget-admission heuristic

The worker estimator (`services/worker/app/budget_pricing.py`) uses the same content
estimator, `_heuristic_tokens`: `max(code points, utf-8 bytes // 4)`; `estimate_prompt_tokens`
adds the fixed per-message framing (`TOKENS_PER_MESSAGE` twice) around the system-prompt and
user-content content estimates. `services/worker/tests/unit/test_budget_pricing_accuracy.py`
replays the same committed 14-vector corpus (same provenance and canonical digest) through
`_heuristic_tokens`, keeping the fixed framing out of the per-content ratio. Measured and
pinned: worst under is 0.451x against `cl100k_base` on emoji (230/510), worst over is 5.45x on
long prose (102351/18781); the test fails if the ratio drops below 0.450 or exceeds 5.451. This
is measured only — no admission behaviour changed; durable hard-cap hold implications and the
Claude ground-truth measured bound remain owner decisions. The proxy test remains separately
pinned.
