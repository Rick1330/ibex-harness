"""P2-17 worker budget-admission heuristic accuracy against the committed corpus.

Replays the committed 14-vector P2-17 corpus through the worker content
estimator (``_heuristic_tokens``: ``max(code points, utf-8 bytes // 4)``) and
pins its ratio against both tokenizer families, mirroring the proxy and
context accuracy tests. It does not change admission behaviour: the measured
width, the durable hard-cap hold implications, and the Claude ground-truth
measured bound stay owner decisions, and P2-17 remains open/partial.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.budget_pricing import (
    DEFAULT_OUTPUT_TOKENS,
    TOKENS_PER_MESSAGE,
    _heuristic_tokens,
    estimate_prompt_tokens,
)

_ROOT = Path(__file__).resolve().parents[4]
_CORPUS_PATH = (
    _ROOT / "engineering" / "evidence" / "p2-17-token-estimate-accuracy" / "corpus.v1.json"
)
_EXPECTED_CORPUS_SHA256 = "30cfd4057130df4f838b92778cc8729c9fc829abc701bc00f36eb7dc4dc251dd"
# Measured worst under ratio: emoji_s1 against cl100k_base, 23/51 = 0.4509...
# A lower ratio means a denser undercount than recorded and fails the test.
_WORST_UNDER_RATIO = 0.450
# Measured worst over ratio: long_near_window_prose_n939, 102351/18781 = 5.4497...
# A higher ratio means more over-reservation than recorded and fails the test.
_WORST_OVER_RATIO = 5.451


def _load_vectors() -> list[dict]:
    corpus = json.loads(_CORPUS_PATH.read_text(encoding="utf-8"))
    assert corpus["schema_version"] == 1
    vectors = corpus["vectors"]
    assert len(vectors) == 14
    assert _content_digest(vectors) == _EXPECTED_CORPUS_SHA256
    return vectors


def _content_digest(vectors: list[dict]) -> str:
    digest = hashlib.sha256()
    for vector in vectors:
        exact = vector["exact_tokens"]
        digest.update(
            (
                f"{vector['id']}\n{vector['category']}\n{vector['unit']}\n"
                f"{vector['repeat']}\n{vector['char_count']}\n{vector['byte_count']}\n"
                f"{exact['o200k_base']}\n{exact['cl100k_base']}\n"
            ).encode()
        )
    return digest.hexdigest()


def _expanded_text(vector: dict) -> str:
    return str(vector["unit"]) * int(vector["repeat"])


def test_corpus_counts_agree_with_expanded_vectors() -> None:
    for vector in _load_vectors():
        text = _expanded_text(vector)
        assert len(text) == vector["char_count"], vector["id"]
        assert len(text.encode("utf-8")) == vector["byte_count"], vector["id"]


def test_heuristic_ratios_stay_within_measured_bounds() -> None:
    # Per-content ratio only: the fixed per-message framing tokens
    # (TOKENS_PER_MESSAGE * 2) are not part of the measured ratio, matching
    # the proxy's per-message content measurement.
    lowest = highest = None
    for vector in _load_vectors():
        heuristic = _heuristic_tokens(_expanded_text(vector))
        for tokens in vector["exact_tokens"].values():
            ratio = heuristic / tokens
            lowest = ratio if lowest is None else min(lowest, ratio)
            highest = ratio if highest is None else max(highest, ratio)
    assert lowest is not None and highest is not None
    assert lowest >= _WORST_UNDER_RATIO, "admission estimate got less conservative than recorded"
    assert highest <= _WORST_OVER_RATIO, "admission estimate got more conservative than recorded"


def test_estimate_prompt_tokens_adds_fixed_framing() -> None:
    system_prompt = "sys prompt"
    user_content = "user body"
    input_tokens, output_tokens = estimate_prompt_tokens(
        system_prompt=system_prompt, user_content=user_content
    )
    assert input_tokens == (
        _heuristic_tokens(system_prompt)
        + TOKENS_PER_MESSAGE
        + _heuristic_tokens(user_content)
        + TOKENS_PER_MESSAGE
    )
    assert output_tokens == DEFAULT_OUTPUT_TOKENS
