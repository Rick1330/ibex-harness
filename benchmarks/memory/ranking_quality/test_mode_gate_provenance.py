"""Provenance checks for the multi-mode gate: identity parsing and mismatch refusal.

The gate must not compare a run against a baseline recorded on another corpus, seed, or
commit, and an artifact or baseline without provenance is an input error rather than a pass.
These tests keep the identity and provenance contract separate from the scoring gate cases.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

_RANK_DIR = Path(__file__).resolve().parent
_MEMORY_DIR = _RANK_DIR.parents[2] / "services" / "memory"
for _path in (_MEMORY_DIR, _RANK_DIR.parent, _RANK_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import check_mode_gate as gate_cli
import provenance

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


class TestArtifactProvenance:
    def test_an_artifact_without_provenance_is_rejected(self, tmp_path: Path) -> None:
        document = _artifact()
        del document["provenance"]
        path = _write(tmp_path, "m.json", document)

        with pytest.raises(gate_cli.GateInputError, match="no provenance object"):
            gate_cli.load_artifact(path)

    def test_an_artifact_with_non_object_provenance_is_rejected(
        self, tmp_path: Path
    ) -> None:
        document = _artifact()
        document["provenance"] = "recorded"
        path = _write(tmp_path, "m.json", document)

        with pytest.raises(gate_cli.GateInputError, match="provenance must be an object"):
            gate_cli.load_artifact(path)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("gold_set_hash", "B" * 64),
            ("gold_set_hash", "0" * 63),
            ("seed", True),
            ("seed", "20261103"),
        ],
    )
    def test_malformed_artifact_identity_is_rejected(
        self, tmp_path: Path, field: str, value: Any
    ) -> None:
        document = _artifact()
        document["provenance"][field] = value
        path = _write(tmp_path, "m.json", document)

        with pytest.raises(gate_cli.GateInputError, match=f"provenance.{field}"):
            gate_cli.load_artifact(path)

    @pytest.mark.parametrize("field", ["gold_set_hash", "seed"])
    def test_missing_artifact_identity_is_rejected(
        self, tmp_path: Path, field: str
    ) -> None:
        document = _artifact()
        del document["provenance"][field]
        path = _write(tmp_path, "m.json", document)

        with pytest.raises(gate_cli.GateInputError, match=f"provenance.{field}"):
            gate_cli.load_artifact(path)


class TestBaselineIdentity:
    @pytest.mark.parametrize("field", ["sha", "gold_set_hash", "seed"])
    def test_a_baseline_missing_its_identity_is_rejected(
        self, tmp_path: Path, field: str
    ) -> None:
        document = _baseline()
        del document[field]
        path = _write(tmp_path, "b.json", document)

        with pytest.raises(gate_cli.GateInputError, match=field):
            gate_cli.load_baseline(path)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("sha", "A" * 40),
            ("sha", "a" * 39),
            ("gold_set_hash", "B" * 64),
            ("gold_set_hash", "0" * 63),
            ("seed", True),
            ("seed", "20261103"),
        ],
    )
    def test_a_baseline_with_malformed_identity_is_rejected(
        self, tmp_path: Path, field: str, value: Any
    ) -> None:
        document = _baseline()
        document[field] = value
        path = _write(tmp_path, "b.json", document)

        with pytest.raises(gate_cli.GateInputError, match=field):
            gate_cli.load_baseline(path)


class TestProvenanceMismatch:
    def _parsed(
        self, tmp_path: Path, artifact: dict[str, Any], baseline: dict[str, Any]
    ) -> tuple[Any, Any]:
        return (
            gate_cli.load_artifact(_write(tmp_path, "m.json", artifact)),
            gate_cli.load_baseline(_write(tmp_path, "b.json", baseline)),
        )

    def test_another_corpus_hash_is_refused(self, tmp_path: Path) -> None:
        artifact = _artifact()
        artifact["provenance"]["gold_set_hash"] = "c" * 64
        artifact["provenance"]["corpus_hash"] = "c" * 64
        parsed = self._parsed(tmp_path, artifact, _baseline())

        with pytest.raises(gate_cli.GateInputError, match="corpus"):
            gate_cli.require_same_experiment(*parsed)

    def test_another_seed_is_refused(self, tmp_path: Path) -> None:
        artifact = _artifact()
        artifact["provenance"]["seed"] = SEED + 1
        parsed = self._parsed(tmp_path, artifact, _baseline())

        with pytest.raises(gate_cli.GateInputError, match="seed"):
            gate_cli.require_same_experiment(*parsed)


class TestCommittedBaselineIdentity:
    def test_the_baseline_identifies_its_commit_corpus_and_seed(self) -> None:
        baseline = gate_cli.load_baseline(gate_cli.BASELINE_PATH)
        gold = json.loads((_RANK_DIR / "gold_set_v2.json").read_text(encoding="utf-8"))

        assert baseline.sha == "de2856cfb148de2d2b6281d860fcbc5ea54fd051"
        assert (
            baseline.gold_set_hash
            == "ea7d50cbc23e997fd6da70f5b78d47b1635db0c90c197dbb0175bd30f51ade72"
        )
        assert baseline.gold_set_hash == provenance.corpus_identity("gold")[0]
        assert baseline.seed == 20261103
        assert baseline.seed == gold["seed"]


class TestOldArtifactWithoutProvenance:
    def test_an_old_artifact_without_provenance_writes_a_failed_verdict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A modes-latest.json written before provenance existed must fail closed as an input
        # error (exit 2) with its verdict on disk, not pass or crash without a report.
        monkeypatch.setattr(gate_cli, "_RANK_DIR", tmp_path)
        artifact = _artifact()
        del artifact["provenance"]
        report_path = tmp_path / "out" / "modes-gate.json"

        code = gate_cli.main(
            [
                "gate",
                "--artifact",
                str(_write(tmp_path, "m.json", artifact)),
                "--baseline",
                str(_write(tmp_path, "b.json", _baseline())),
                "--report-out",
                str(report_path),
            ]
        )

        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert code == 2
        assert report["status"] == "fail"
        assert report["failures"][0]["check"] == "input"
        assert "no provenance object" in report["failures"][0]["detail"]
