"""Shared fixtures for the multi-mode gate tests.

The gate tests build synthetic artifacts and baselines with matching provenance identity.
Keeping those builders in one place stops the two test modules from drifting apart on what
a well-formed document looks like.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

GOLD_SET = "ranking_quality_v2"
RERANKER = "stub/lexical-overlap@1"
BASELINE_SHA = "a" * 40
GOLD_SET_HASH = "b" * 64
SEED = 20261103
MODES = ("dense_only", "hybrid", "hybrid_rerank", "full_graph")


def _mode_row(overall: float, *, non_graph: float | None = None) -> dict[str, Any]:
    return {
        "ndcg_at_10": overall,
        "non_graph_ndcg_at_10": overall if non_graph is None else non_graph,
        "graph_ndcg_at_10": overall,
        "query_count": 30,
        "per_subset_counts": {"dense": 10, "lexical": 10, "graph": 10},
    }


def _artifact_provenance() -> dict[str, Any]:
    return {
        "status": "recorded",
        "corpus_hash": GOLD_SET_HASH,
        "gold_set_hash": GOLD_SET_HASH,
        "seed": SEED,
    }


def _artifact(**scores: float) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "benchmark": "ranking_quality",
        "gold_set": GOLD_SET,
        "reranker": RERANKER,
        "provenance": _artifact_provenance(),
        "modes": {name: _mode_row(scores.get(name, 0.80)) for name in MODES},
    }


def _baseline(*, distinguished: bool = False, **scores: float) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "benchmark": "ranking_quality",
        "gold_set": GOLD_SET,
        "reranker": RERANKER,
        "sha": BASELINE_SHA,
        "gold_set_hash": GOLD_SET_HASH,
        "seed": SEED,
        "graph_mode_distinguished": distinguished,
        "baseline": {name: scores.get(name, 0.80) for name in MODES},
    }


def _write(directory: Path, name: str, document: Any) -> Path:
    path = directory / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path
