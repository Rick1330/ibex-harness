#!/usr/bin/env python3
"""In-process context assembly latency harness (local measurement only).

Runs ``ContextAssembler.assemble`` directly on an asyncio event loop with fixed
in-memory directive/memory stubs: no gRPC server, network, database, or Redis.
It is a local diagnostic harness for the RQ3-B phase 1 measurement backlog
(GAP-004 / P1-52), not a hosted SLO artifact and not a published number.

The 50 ms p95 and 100 ms p99 budgets are unratified targets. ``--enforce`` is
off by default so latency noise never fails a run; even with ``--enforce`` the
exit status only reflects the budget check.

Timing scope: assembler, settings, and request construction and warmup calls
are outside the timed region; each sample times only
``await ContextAssembler.assemble(request)``, which includes stub event-loop
scheduling and formatter nonce generation.

Examples::

  services/context/.venv/bin/python benchmarks/context/assemble_inprocess.py
  services/context/.venv/bin/python benchmarks/context/assemble_inprocess.py \\
      --warmup 100 --samples 2000 --json /tmp/context-inprocess.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

_ROOT = Path(__file__).resolve().parents[2]
_CONTEXT = _ROOT / "services" / "context"
if str(_CONTEXT) not in sys.path:
    sys.path.insert(0, str(_CONTEXT))

from app.assemble import AssembleRequest, ContextAssembler
from app.budget import Message
from app.clients.directive import DirectivePayload
from app.clients.memory import MemoryHitPayload
from app.config import ContextSettings
from app.retrieval import ParallelRetriever
from pydantic import SecretStr

ORG = UUID("550e8400-e29b-41d4-a716-446655440000")
AGENT = UUID("550e8400-e29b-41d4-a716-446655440001")
MODEL = "gpt-4o-mini"
METHOD = "in_process_context_assembly"
P95_BUDGET_MS = 50.0
P99_BUDGET_MS = 100.0


@dataclass(frozen=True, slots=True)
class HarnessConfig:
    warmup: int
    samples: int
    enforce: bool
    json_target: str | None


@dataclass(frozen=True, slots=True)
class Measurement:
    durations_ns: tuple[int, ...]
    observed_level: str
    degradation_ok: bool


class _StubDirective:
    async def lookup(self, _org_id: object, _agent_id: object) -> DirectivePayload:
        await asyncio.sleep(0)
        return DirectivePayload(
            content="Be careful.",
            injection_mode="system_first",
            version_id=None,
        )


class _StubMemory:
    """Fixed hot/cold hits carrying the harness tenant ids."""

    def __init__(self, hot: tuple[MemoryHitPayload, ...], cold: tuple[MemoryHitPayload, ...]):
        self._hot = list(hot)
        self._cold = list(cold)

    async def get_hot_memories(self, *_args, **_kwargs):
        await asyncio.sleep(0)
        return self._hot

    async def search_memories(self, *_args, **_kwargs):
        await asyncio.sleep(0)
        return self._cold


def _settings() -> ContextSettings:
    return ContextSettings.model_construct(
        environment="development",
        timeout_ms=45.0,
        deadline_ms=40.0,
        directive_timeout_ms=5.0,
        hot_timeout_ms=15.0,
        cold_timeout_ms=45.0,
        formatter_nonce_bytes=16,
        packer_dp_cell_ceiling=70 * 6251,
        packer_max_consecutive_skips=5,
        grpc_addr="127.0.0.1:0",
        memory_base_url="",
        memory_api_token=SecretStr(""),
        grpc_service_token=SecretStr(""),
        redis_url="",
    )


def _fixed_hits() -> tuple[tuple[MemoryHitPayload, ...], tuple[MemoryHitPayload, ...]]:
    hot = MemoryHitPayload(
        memory_id="550e8400-e29b-41d4-a716-446655440010",
        org_id=str(ORG),
        agent_id=str(AGENT),
        content="hot preference " + ("x" * 64),
        category="preference",
        confidence=0.9,
        similarity=0.85,
        rank=1,
        source="hot_cache",
    )
    cold = MemoryHitPayload(
        memory_id="550e8400-e29b-41d4-a716-446655440011",
        org_id=str(ORG),
        agent_id=str(AGENT),
        content="cold fact " + ("y" * 64),
        category="factual",
        confidence=0.8,
        similarity=0.75,
        rank=1,
        source="vector",
    )
    return (hot,), (cold,)


def _build_assembler() -> ContextAssembler:
    settings = _settings()
    hot, cold = _fixed_hits()
    retriever = ParallelRetriever(
        settings=settings,
        memory=_StubMemory(hot, cold),  # type: ignore[arg-type]
        directive=_StubDirective(),  # type: ignore[arg-type]
    )
    return ContextAssembler(settings=settings, retriever=retriever)


def _request() -> AssembleRequest:
    return AssembleRequest(
        org_id=ORG,
        agent_id=AGENT,
        query="theme",
        model=MODEL,
        recent_messages=[Message(role="user", content="hello")],
    )


def nearest_rank_percentile(sorted_samples: list[int], p: float) -> float:
    """Nearest-rank percentile over an ascending list; 0.0 for an empty list."""
    if not sorted_samples:
        return 0.0
    percentile = min(max(p, 0.0), 1.0)
    if percentile <= 0.0:
        return float(sorted_samples[0])
    rank = math.ceil(percentile * len(sorted_samples))
    rank = max(1, min(rank, len(sorted_samples)))
    return float(sorted_samples[rank - 1])


def summarize_samples_ms(durations_ns: list[int]) -> dict[str, float]:
    """Return p50/p95/p99/mean/min/max in milliseconds over raw nanosecond samples."""
    ordered = sorted(durations_ns)
    if not ordered:
        return dict.fromkeys(
            ("p50_ms", "p95_ms", "p99_ms", "mean_ms", "min_ms", "max_ms"), 0.0
        )
    return {
        "p50_ms": nearest_rank_percentile(ordered, 0.50) / 1_000_000.0,
        "p95_ms": nearest_rank_percentile(ordered, 0.95) / 1_000_000.0,
        "p99_ms": nearest_rank_percentile(ordered, 0.99) / 1_000_000.0,
        "mean_ms": sum(ordered) / len(ordered) / 1_000_000.0,
        "min_ms": ordered[0] / 1_000_000.0,
        "max_ms": ordered[-1] / 1_000_000.0,
    }


async def _run_measurement(config: HarnessConfig) -> Measurement:
    assembler = _build_assembler()
    request = _request()
    levels: set[str] = set()
    for _ in range(config.warmup):
        result = await assembler.assemble(request)
        levels.add(result.degradation_level)
    durations_ns: list[int] = []
    for _ in range(config.samples):
        started = time.perf_counter_ns()
        result = await assembler.assemble(request)
        durations_ns.append(time.perf_counter_ns() - started)
        levels.add(result.degradation_level)
    ok = levels == {"L0"}
    observed = "L0" if ok else ",".join(sorted(levels))
    return Measurement(tuple(durations_ns), observed, ok)


def _cpu_model() -> str | None:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("model name") and ":" in line:
                    return line.split(":", 1)[1].strip() or None
    except OSError:
        pass
    return platform.processor() or None


def _meminfo_mb() -> tuple[float | None, float | None]:
    values: dict[str, int] = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                fields = rest.split()
                if key in {"MemTotal", "MemAvailable"} and fields:
                    values[key] = int(fields[0])
    except (OSError, ValueError):
        return None, None
    total = round(values["MemTotal"] / 1024.0, 1) if "MemTotal" in values else None
    available = (
        round(values["MemAvailable"] / 1024.0, 1) if "MemAvailable" in values else None
    )
    return total, available


def _platform_info() -> dict[str, object]:
    mem_total_mb, mem_available_mb = _meminfo_mb()
    return {
        "captured_at": datetime.now(UTC).isoformat(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "cpu_model": _cpu_model(),
        "mem_total_mb": mem_total_mb,
        "mem_available_mb": mem_available_mb,
    }


def _build_payload(
    config: HarnessConfig,
    measurement: Measurement,
    percentiles: dict[str, float],
) -> dict[str, object]:
    return {
        "method": METHOD,
        "samples": config.samples,
        "warmup": config.warmup,
        "percentiles": percentiles,
        "budget_targets_ms": {"p95": P95_BUDGET_MS, "p99": P99_BUDGET_MS},
        "enforced": config.enforce,
        "degradation_level": measurement.observed_level,
        "degradation_ok": measurement.degradation_ok,
        "runtime": _platform_info(),
    }


def _budget_violation(payload: dict[str, object]) -> str | None:
    percentiles = payload["percentiles"]
    if not isinstance(percentiles, dict):
        return None
    p95 = float(percentiles["p95_ms"])
    p99 = float(percentiles["p99_ms"])
    if p95 > P95_BUDGET_MS:
        return f"FAIL: p95 {p95:.3f}ms exceeds {P95_BUDGET_MS}ms target"
    if p99 > P99_BUDGET_MS:
        return f"FAIL: p99 {p99:.3f}ms exceeds {P99_BUDGET_MS}ms target"
    return None


def _print_summary(payload: dict[str, object]) -> None:
    percentiles = payload["percentiles"]
    if not isinstance(percentiles, dict):
        raise TypeError("payload percentiles must be a dict")
    print(
        f"context_assemble_inprocess method={payload['method']} "
        f"warmup={payload['warmup']} samples={payload['samples']} "
        f"degradation_level={payload['degradation_level']}"
    )
    print(
        f"latencies mean_ms={percentiles['mean_ms']:.3f} "
        f"p50_ms={percentiles['p50_ms']:.3f} "
        f"p95_ms={percentiles['p95_ms']:.3f} "
        f"p99_ms={percentiles['p99_ms']:.3f} "
        f"min_ms={percentiles['min_ms']:.3f} "
        f"max_ms={percentiles['max_ms']:.3f}"
    )
    print(
        f"budget_targets p95_ms={P95_BUDGET_MS:g} p99_ms={P99_BUDGET_MS:g} "
        f"enforced={str(payload['enforced']).lower()}"
    )


def _parse_positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be an integer, got {raw!r}") from exc
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {raw!r}")
    return value


def _parse_positive_samples(raw: str) -> int:
    value = _parse_positive_int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {raw!r}")
    return value


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--warmup",
        type=_parse_positive_int,
        default=50,
        help="Warmup calls before timing (default 50).",
    )
    parser.add_argument(
        "--samples",
        type=_parse_positive_samples,
        default=500,
        help="Timed calls (default 500; minimum 1).",
    )
    parser.add_argument(
        "--json",
        nargs="?",
        const="-",
        default=None,
        metavar="PATH",
        help="Write JSON result to PATH; omit PATH or pass '-' to print JSON to stdout.",
    )
    parser.add_argument(
        "--enforce",
        action="store_true",
        help=f"Exit non-zero when p95 > {P95_BUDGET_MS:g}ms or p99 > {P99_BUDGET_MS:g}ms.",
    )
    return parser.parse_args(argv)


def _emit_output(config: HarnessConfig, payload: dict[str, object]) -> None:
    if config.json_target == "-":
        print(json.dumps(payload, indent=2, allow_nan=False))
        return
    _print_summary(payload)
    if config.json_target is None:
        return
    target = Path(config.json_target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _failure_reason(
    config: HarnessConfig, payload: dict[str, object], measurement: Measurement
) -> str | None:
    if not measurement.degradation_ok:
        return (
            f"FAIL: expected degradation_level L0, "
            f"observed {measurement.observed_level}"
        )
    if not config.enforce:
        return None
    return _budget_violation(payload)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    config = HarnessConfig(
        warmup=args.warmup,
        samples=args.samples,
        enforce=args.enforce,
        json_target=args.json,
    )
    measurement = asyncio.run(_run_measurement(config))
    percentiles = summarize_samples_ms(list(measurement.durations_ns))
    payload = _build_payload(config, measurement, percentiles)

    _emit_output(config, payload)
    reason = _failure_reason(config, payload, measurement)
    if reason is not None:
        print(reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
