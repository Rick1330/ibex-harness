"""Configuration, constants, and retry-delay tests for outbox dispatch."""

from __future__ import annotations

import pytest

from app import enqueue_dispatch as mod
from app.enqueue_dispatch import DISPATCH_OUTCOMES


def test_dispatch_config_cannot_override_poison_fence() -> None:
    assert not hasattr(mod.DispatchConfig(), "max_attempts")
    with pytest.raises(TypeError):
        mod.DispatchConfig(max_attempts=2)  # type: ignore[call-arg]


def test_dispatch_constants() -> None:
    assert mod.DISPATCH_BATCH_SIZE == 8
    assert mod.DISPATCH_LEASE_SECONDS == 60.0
    assert mod.DISPATCH_MAX_ATTEMPTS == 8
    assert mod.DISPATCH_BACKOFF_BASE_SECONDS == 30.0
    assert mod.DISPATCH_BACKOFF_CAP_SECONDS == 3600.0
    assert mod.DISPATCH_JITTER_FRACTION == 0.25
    assert mod.DISPATCH_TASK_SOFT_TIME_LIMIT_SECONDS == 120
    assert mod.DISPATCH_TASK_TIME_LIMIT_SECONDS == 180
    assert mod.POISON_RETENTION_DAYS == 30
    assert mod.MAX_OUTBOX_PAYLOAD_BYTES == 1_048_576
    assert DISPATCH_OUTCOMES == (
        "claimed",
        "dispatched",
        "failed",
        "poisoned",
        "skipped",
        "pruned_poison",
    )


@pytest.mark.parametrize(
    "attempts,expected",
    [(1, 30.0), (2, 60.0), (7, 1920.0), (8, 3600.0), (99, 3600.0)],
)
def test_retry_delay_curve(attempts: int, expected: float) -> None:
    assert mod.retry_delay(attempts) == expected


@pytest.mark.parametrize(
    "attempts,jitter,expected",
    [
        (1, 1.0, 37.5),
        (1, -1.0, 22.5),
        (2, 0.5, 67.5),
        (8, 1.0, 3600.0),
    ],
)
def test_retry_delay_jitter_is_bounded(
    attempts: int, jitter: float, expected: float
) -> None:
    assert mod.retry_delay(attempts, jitter) == expected
