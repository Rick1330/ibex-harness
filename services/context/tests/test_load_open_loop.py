"""Prove open-loop load scheduling keeps multiple RPCs in flight."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_HARNESS = _ROOT / "benchmarks" / "context"
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

from assemble_load import (
    _complete_token_gate_error,
    _drive_open_loop,
    _DriveStats,
    _LoadPlan,
    _parse_error_rate,
    _token_fields,
)


@pytest.mark.parametrize("raw", ("0", "0.0", "0.5", "1", "1.0"))
def test_parse_error_rate_accepts_unit_interval(raw: str) -> None:
    assert _parse_error_rate(raw) == float(raw)


@pytest.mark.parametrize("raw", ("-0.1", "1.01", "nan", "NaN", "inf", "-inf", "abc"))
def test_parse_error_rate_rejects_invalid(raw: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_error_rate(raw)


@pytest.mark.asyncio
async def test_open_loop_keeps_requests_in_flight() -> None:
    """When each call is slower than the launch interval, concurrency > 1."""
    in_flight = 0
    peak = 0
    lock = asyncio.Lock()

    async def slow_stub(
        _req: object,
        timeout: float = 1.0,
        metadata: object = None,
    ) -> object:
        del timeout, metadata
        nonlocal in_flight, peak
        async with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        await asyncio.sleep(0.05)
        async with lock:
            in_flight -= 1
        return object()

    started = time.perf_counter()
    stats = await _drive_open_loop(
        slow_stub,
        object,
        "test-token",
        _LoadPlan(duration_s=0.12, target_rps=100),
    )
    elapsed = time.perf_counter() - started
    assert stats.latencies_ms
    assert stats.attempted == stats.succeeded
    assert stats.tokens_used == ()
    assert stats.component_tokens == ()
    assert peak >= 2
    # Open-loop should finish the window without serializing all sleeps.
    assert elapsed < 0.12 + 0.05 * len(stats.latencies_ms)


@pytest.mark.asyncio
async def test_open_loop_collects_complete_and_component_tokens() -> None:
    async def token_stub(
        _req: object,
        timeout: float = 1.0,
        metadata: object = None,
    ) -> object:
        del timeout, metadata
        await asyncio.sleep(0.005)
        return SimpleNamespace(
            tokens_used=90,
            directive_tokens=3,
            history_tokens=3,
            memory_tokens=50,
        )

    stats = await _drive_open_loop(
        token_stub,
        object,
        "test-token",
        _LoadPlan(duration_s=0.08, target_rps=100),
    )
    assert stats.succeeded > 0
    assert len(stats.tokens_used) == len(stats.component_tokens) == stats.succeeded
    assert set(stats.tokens_used) == {90}
    assert set(stats.component_tokens) == {56}


def test_token_fields_reads_response_or_returns_none() -> None:
    response = SimpleNamespace(
        tokens_used=90,
        directive_tokens=3,
        history_tokens=3,
        memory_tokens=50,
    )
    assert _token_fields(response) == (90, 56)
    assert _token_fields(object()) == (None, None)


def test_complete_token_gate_accepts_total_above_components() -> None:
    stats = _DriveStats(
        (1.0,),
        1,
        1,
        0,
        tokens_used=(90,),
        component_tokens=(56,),
    )
    assert _complete_token_gate_error(stats) is None


def test_complete_token_gate_rejects_total_not_above_components() -> None:
    cases = (
        (
            "equal sample",
            _DriveStats(
                (1.0,),
                1,
                1,
                0,
                tokens_used=(56,),
                component_tokens=(56,),
            ),
        ),
        (
            "later incomplete sample",
            _DriveStats(
                (1.0, 1.0),
                2,
                2,
                0,
                tokens_used=(90, 56),
                component_tokens=(56, 56),
            ),
        ),
    )
    for label, stats in cases:
        error = _complete_token_gate_error(stats)
        assert error is not None, label
        assert "FAIL" in error, label
        assert "56" in error, label


def test_complete_token_gate_rejects_missing_or_partial_token_samples() -> None:
    cases = (
        ("zero samples", _DriveStats((1.0,), 1, 1, 0)),
        (
            "partial samples",
            _DriveStats(
                (1.0, 1.0),
                2,
                2,
                0,
                tokens_used=(90,),
                component_tokens=(56,),
            ),
        ),
    )
    for label, stats in cases:
        error = _complete_token_gate_error(stats)
        assert error is not None, label
        assert "FAIL" in error, label
