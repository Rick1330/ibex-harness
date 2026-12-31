"""Exercise the context stub artifact and the commands used by its CI gate."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

import jsonschema
import pytest
from benchmark_test_support import ROOT, SCRIPTS, load_module
from jsonschema import Draft202012Validator

load = load_module("assemble_load", ROOT / "benchmarks/context/assemble_load.py")
HARNESS = load_module(
    "assemble_inprocess", ROOT / "benchmarks/context/assemble_inprocess.py"
)
VALIDATOR = load_module(
    "validate_published_context_assembly",
    SCRIPTS / "validate_published_context_assembly.py",
)
SCHEMA = ROOT / "benchmarks/data-schema/context-assembly-benchmark-data.schema.json"
DATA_NAME = "context-assembly-benchmark-data.json"
EXPECTED = {
    "profile": "stub",
    "rps": 500,
    "duration_s": 10.0,
    "attempted": 5,
    "succeeded": 4,
    "failed": 1,
    "error_rate": 0.2,
    "mean_ms": 2.5,
    "p50_ms": 2.0,
    "p95_ms": 3.0,
    "p99_ms": 3.0,
}


# Codacy excludes the repo's pytest-assert test trees (.codacy.yml), but
# benchmarks/scripts is outside them; the sibling gate tests there assert
# through unittest.TestCase methods. Assertion methods still raise plain
# AssertionError, so pytest keeps collecting these functions unchanged.
_CASES = unittest.TestCase()


def _run_harness(monkeypatch, stats, options) -> int:
    options = {"profile": "stub", "rps": "500", "max_error_rate": 0.0, **options}

    async def synthetic_run(*_args):
        return stats

    monkeypatch.setattr(load, "_run_stub", synthetic_run)
    monkeypatch.setattr(load, "_run_live", synthetic_run)
    monkeypatch.setattr(sys, "argv", [
        "assemble_load.py", "--profile", options["profile"], "--rps", str(options["rps"]),
        "--duration", "10",
        "--max-error-rate", str(options["max_error_rate"]), "--json", DATA_NAME,
    ])
    try:
        return load.main()
    except SystemExit as exc:
        return exc.code


def _run_validator(monkeypatch) -> tuple[int, str]:
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "argv", [
        "validate_published_context_assembly.py", "--strict", DATA_NAME,
    ])
    with contextlib.redirect_stderr(stderr):
        try:
            VALIDATOR.main()
            code = 0
        except SystemExit as exc:
            code = exc.code
        except jsonschema.ValidationError as exc:
            # A CLI run would die on this traceback; mirror its final line.
            sys.stderr.write(f"{type(exc).__module__}.{type(exc).__name__}: {exc}\n")
            code = 1
    return code, stderr.getvalue()


def test_harness_serializes_and_validates_stub_result(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stats = load._DriveStats(
        (1.0, 2.0, 3.0, 4.0),
        5,
        4,
        1,
        tokens_used=(90, 90, 90, 90),
        component_tokens=(56, 56, 56, 56),
    )
    _CASES.assertEqual(_run_harness(monkeypatch, stats, {"max_error_rate": 0.2}), 0)
    payload = json.loads(Path(DATA_NAME).read_text(encoding="utf-8"))
    _CASES.assertEqual(payload, EXPECTED)
    jsonschema.validate(payload, json.loads(SCHEMA.read_text(encoding="utf-8")))
    code, stderr = _run_validator(monkeypatch)
    _CASES.assertEqual(code, 0, stderr)


def test_harness_prints_complete_tokens_and_keeps_artifact(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    stats = load._DriveStats(
        (1.0, 2.0, 3.0, 4.0),
        5,
        4,
        1,
        tokens_used=(90, 95, 90, 92),
        component_tokens=(56, 56, 56, 56),
    )
    _CASES.assertEqual(_run_harness(monkeypatch, stats, {"max_error_rate": 0.2}), 0)
    captured = capsys.readouterr()
    _CASES.assertIn("complete_tokens_used min=90 max=95 samples=4", captured.out)
    payload = json.loads(Path(DATA_NAME).read_text(encoding="utf-8"))
    _CASES.assertEqual(payload, EXPECTED)


def test_harness_rejects_complete_total_not_above_components(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    stats = load._DriveStats(
        (1.0,),
        1,
        1,
        0,
        tokens_used=(56,),
        component_tokens=(56,),
    )
    _CASES.assertEqual(_run_harness(monkeypatch, stats, {}), 1)
    captured = capsys.readouterr()
    _CASES.assertIn("complete_tokens_used", captured.out)
    _CASES.assertIn("FAIL", captured.err)
    _CASES.assertIn("complete tokens_used 56", captured.err)


def test_harness_rejects_missing_complete_token_samples(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stats = load._DriveStats((1.0,), 1, 1, 0)
    _CASES.assertEqual(_run_harness(monkeypatch, stats, {}), 1)


@pytest.mark.parametrize("case", [
    ("stub", 49.99, 100, 0, 0.0, 0),
    ("stub", 50.0, 100, 0, 0.0, 1),
    ("stub", 50.01, 100, 0, 0.0, 1),
    ("stub", 1.0, 100, 1, 0.0, 1),
    ("stub", 1.0, 100, 1, 0.01, 0),
    ("stub", 1.0, 100, 1, 0.02, 0),
    ("live", 50.0, 100, 0, 0.0, 0),
    ("stub", 0.0, 100, 100, 0.0, 2),
])
def test_harness_gate_exit_codes(tmp_path, monkeypatch, case):
    profile, latency, attempted, failed, max_error_rate, expected = case
    monkeypatch.chdir(tmp_path)
    succeeded = attempted - failed
    stats = load._DriveStats(
        (latency,) * succeeded,
        attempted,
        succeeded,
        failed,
        tokens_used=(90,) * succeeded,
        component_tokens=(56,) * succeeded,
    )
    _CASES.assertEqual(
        _run_harness(
            monkeypatch, stats,
            {"profile": profile, "max_error_rate": max_error_rate},
        ),
        expected,
    )


@pytest.mark.parametrize("rps", [-1, 0, 1, 2])
def test_harness_rps_artifact_schema_invariant(tmp_path, monkeypatch, rps):
    monkeypatch.chdir(tmp_path)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    minimum = schema["properties"]["rps"]["minimum"]
    stats = load._DriveStats(
        (1.0,),
        1,
        1,
        0,
        tokens_used=(90,),
        component_tokens=(56,),
    )
    code = _run_harness(monkeypatch, stats, {"rps": str(rps)})
    if rps < minimum:
        _CASES.assertNotEqual(code, 0)
        _CASES.assertFalse(
            Path(DATA_NAME).exists(),
            f"rps={rps}: harness exited {code} but wrote {DATA_NAME}",
        )
    else:
        _CASES.assertEqual(code, 0)
        payload = json.loads(Path(DATA_NAME).read_text(encoding="utf-8"))
        _CASES.assertEqual(
            list(Draft202012Validator(schema).iter_errors(payload)),
            [],
            f"rps={rps}: harness wrote an artifact the schema rejects",
        )


@pytest.mark.parametrize("field", EXPECTED)
def test_schema_requires_result_fields(field):
    payload = dict(EXPECTED)
    del payload[field]
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, schema)


@pytest.mark.parametrize("field", EXPECTED)
def test_schema_rejects_wrong_field_types(field):
    payload = {**EXPECTED, field: []}
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, schema)


def test_schema_rejects_live_profile():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**EXPECTED, "profile": "live"}, schema)


@pytest.mark.parametrize("payload", [
    {key: value for key, value in EXPECTED.items() if key != "profile"},
    {**EXPECTED, "p99_ms": "invalid"},
])
def test_validator_cli_rejects_malformed_artifact(tmp_path, monkeypatch, payload):
    monkeypatch.chdir(tmp_path)
    Path(DATA_NAME).write_text(json.dumps(payload), encoding="utf-8")
    code, stderr = _run_validator(monkeypatch)
    _CASES.assertNotEqual(code, 0)
    _CASES.assertIn("ValidationError", stderr)


def test_validator_cli_rejects_missing_artifact(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, stderr = _run_validator(monkeypatch)
    _CASES.assertNotEqual(code, 0)
    _CASES.assertIn("file not found", stderr)


def test_strict_validator_requires_jsonschema(tmp_path, monkeypatch):
    validator = load_module(
        "validate_published_context_assembly",
        SCRIPTS / "validate_published_context_assembly.py",
    )
    monkeypatch.chdir(tmp_path)
    Path(DATA_NAME).write_text(json.dumps(EXPECTED), encoding="utf-8")
    monkeypatch.setattr(validator.published_suite_validate, "jsonschema", None)
    with pytest.raises(SystemExit) as exc:
        validator.main(["--strict", DATA_NAME])
    _CASES.assertNotEqual(exc.value.code, 0)


# --- In-process context assembly harness (benchmarks/context/assemble_inprocess.py) ---


def test_inprocess_nearest_rank_percentile_fixed_values():
    ordered = list(range(1, 101))
    _CASES.assertEqual(HARNESS.nearest_rank_percentile(ordered, 0.50), 50.0)
    _CASES.assertEqual(HARNESS.nearest_rank_percentile(ordered, 0.95), 95.0)
    _CASES.assertEqual(HARNESS.nearest_rank_percentile(ordered, 0.99), 99.0)
    _CASES.assertEqual(HARNESS.nearest_rank_percentile(ordered, 0.0), 1.0)
    _CASES.assertEqual(HARNESS.nearest_rank_percentile(ordered, 1.0), 100.0)


def test_inprocess_nearest_rank_percentile_edges():
    _CASES.assertEqual(HARNESS.nearest_rank_percentile([], 0.50), 0.0)
    _CASES.assertEqual(HARNESS.nearest_rank_percentile([7], 0.99), 7.0)
    summary = HARNESS.summarize_samples_ms([])
    _CASES.assertTrue(all(value == 0.0 for value in summary.values()))


def test_inprocess_summarize_samples_ms_fixed_values():
    samples = [1_000_000, 2_000_000, 3_000_000, 4_000_000, 10_000_000]
    summary = HARNESS.summarize_samples_ms(samples)
    _CASES.assertEqual(summary["p50_ms"], 3.0)
    _CASES.assertEqual(summary["p95_ms"], 10.0)
    _CASES.assertEqual(summary["p99_ms"], 10.0)
    _CASES.assertEqual(summary["min_ms"], 1.0)
    _CASES.assertEqual(summary["max_ms"], 10.0)
    _CASES.assertEqual(summary["mean_ms"], 4.0)


def test_inprocess_cli_json_shape_and_degradation_level():
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = HARNESS.main(["--samples", "5", "--warmup", "1", "--json"])
    _CASES.assertEqual(code, 0)
    payload = json.loads(stdout.getvalue())
    _CASES.assertEqual(payload["method"], "in_process_context_assembly")
    _CASES.assertEqual(payload["samples"], 5)
    _CASES.assertEqual(payload["warmup"], 1)
    _CASES.assertEqual(payload["degradation_level"], "L0")
    _CASES.assertIs(payload["degradation_ok"], True)
    _CASES.assertIs(payload["enforced"], False)
    _CASES.assertEqual(payload["budget_targets_ms"], {"p95": 50.0, "p99": 100.0})
    for key in ("p50_ms", "p95_ms", "p99_ms", "mean_ms", "min_ms", "max_ms"):
        _CASES.assertIn(key, payload["percentiles"])
        _CASES.assertGreaterEqual(payload["percentiles"][key], 0.0)
    runtime = payload["runtime"]
    for key in (
        "captured_at",
        "python",
        "platform",
        "cpu_model",
        "mem_total_mb",
        "mem_available_mb",
    ):
        _CASES.assertIn(key, runtime)


def test_inprocess_cli_json_file_target(tmp_path):
    target = tmp_path / "out.json"
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = HARNESS.main(
            ["--samples", "5", "--warmup", "1", "--json", str(target)]
        )
    _CASES.assertEqual(code, 0)
    payload = json.loads(target.read_text(encoding="utf-8"))
    _CASES.assertEqual(payload["samples"], 5)
    _CASES.assertIn("context_assemble_inprocess", stdout.getvalue())


def test_inprocess_budget_violation_helper():
    _CASES.assertIsNone(
        HARNESS._budget_violation(
            {"percentiles": {"p95_ms": 50.0, "p99_ms": 100.0}}
        )
    )
    p95_failure = HARNESS._budget_violation(
        {"percentiles": {"p95_ms": 50.01, "p99_ms": 1.0}}
    )
    _CASES.assertIn("p95", p95_failure)
    p99_failure = HARNESS._budget_violation(
        {"percentiles": {"p95_ms": 1.0, "p99_ms": 100.01}}
    )
    _CASES.assertIn("p99", p99_failure)


def test_inprocess_enforce_exits_nonzero_on_budget_violation(monkeypatch):
    monkeypatch.setattr(HARNESS, "P95_BUDGET_MS", 0.0)
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = HARNESS.main(["--samples", "5", "--warmup", "1", "--enforce", "--json"])
    _CASES.assertEqual(code, 1)
    _CASES.assertIn("FAIL", stderr.getvalue())
