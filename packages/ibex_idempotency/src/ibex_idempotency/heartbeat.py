"""Reusable async claim-lease heartbeat helper (ADR-0104).

While a caller owns an idempotency claim, the claim's lease must be refreshed
before it expires so a long-running handler cannot lose the row to a reclaim.
This module provides the shared background loop used by the API, the memory
service, and the worker enqueue surface; each caller keeps its own logging and
metrics through callbacks so no service-specific policy leaks in here.

The heartbeat task is detached from the request task: request cancellation does
not reach it until the caller explicitly awaits :meth:`LeaseHeartbeat.stop`.
``stop`` cancels, drains any in-flight beat, and propagates a caller
cancellation only after the drain completes, so a terminal ledger write can
never race a late heartbeat update.
"""

from __future__ import annotations

import asyncio
import inspect
import math
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

Beat = Callable[[], Awaitable[Any] | Any]
ErrorCallback = Callable[[BaseException], Any]
LostCallback = Callable[[], Any]


@dataclass(frozen=True, slots=True)
class HeartbeatOptions:
    """Per-caller options for :func:`start_lease_heartbeat`."""

    interval_seconds: float | None = None
    beat: Beat | None = None
    on_error: ErrorCallback | None = None
    on_lost: LostCallback | None = None


class LeaseHeartbeat:
    """Handle for one background claim-lease heartbeat task."""

    __slots__ = ("_task",)

    def __init__(self, task: asyncio.Task[None]) -> None:
        self._task = task

    @property
    def task(self) -> asyncio.Task[None]:
        """The underlying heartbeat task (read-only view for diagnostics)."""
        return self._task

    def done(self) -> bool:
        """Whether the heartbeat task has finished (stopped, lost, or failed)."""
        return self._task.done()

    async def stop(self) -> None:
        """Cancel and drain the heartbeat task.

        Idempotent: calling it again on a stopped handle is a no-op. A task
        exception stored on the heartbeat is never raised to the caller. If the
        caller task is cancelled while draining, the in-flight beat is still
        fully drained before the cancellation is propagated.
        """
        task = self._task
        if not task.done():
            task.cancel()
        try:
            await _wait_task_done(task)
        except asyncio.CancelledError:
            await _drain_task_after_cancel(task)
            raise
        with suppress(BaseException):
            task.result()


async def _wait_task_done(task: asyncio.Task[None]) -> None:
    while not task.done():
        await asyncio.wait({task})


async def _drain_task_after_cancel(task: asyncio.Task[None]) -> None:
    while not task.done():
        with suppress(asyncio.CancelledError):
            await asyncio.wait({task})


def start_lease_heartbeat(
    ledger: Any,
    claim: Any,
    options: HeartbeatOptions | None = None,
) -> LeaseHeartbeat | None:
    """Start a detached heartbeat for ``claim`` when the ledger supports it.

    Returns ``None`` when the ledger has no callable ``heartbeat`` attribute or
    when no positive, finite interval is available. ``options.beat`` overrides
    the default ``ledger.heartbeat(claim)`` call (for metrics wrappers);
    otherwise the ledger method is invoked with the claim.

    The loop sleeps ``interval`` before the first beat, so fast handlers write
    nothing to the database. When a beat returns ``False`` the claim is treated
    as lost: ``on_lost`` runs and the loop exits without beating again. A beat
    exception invokes ``on_error`` and schedules the next beat rather than
    failing the owning request.
    """
    heartbeat = getattr(ledger, "heartbeat", None)
    if not callable(heartbeat):
        return None
    opts = options or HeartbeatOptions()
    interval = _resolve_interval(ledger, opts.interval_seconds)
    if interval is None:
        return None
    beat_fn: Beat = opts.beat if callable(opts.beat) else (lambda: heartbeat(claim))
    task = asyncio.create_task(
        _heartbeat_loop(interval, beat_fn, opts.on_error, opts.on_lost),
        name="ibex-idempotency-lease-heartbeat",
    )
    return LeaseHeartbeat(task)


def _resolve_interval(ledger: Any, interval_seconds: float | None) -> float | None:
    raw = (
        interval_seconds
        if interval_seconds is not None
        else getattr(ledger, "heartbeat_interval_seconds", None)
    )
    if raw is None:
        return None
    try:
        interval = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(interval) or interval <= 0:
        return None
    return interval


async def _heartbeat_loop(
    interval: float,
    beat: Beat,
    on_error: ErrorCallback | None,
    on_lost: LostCallback | None,
) -> None:
    keep_beating = True
    while keep_beating:
        keep_beating = await _beat_once_after_interval(interval, beat, on_error)
    await _notify_lost(on_lost)


async def _beat_once_after_interval(
    interval: float,
    beat: Beat,
    on_error: ErrorCallback | None,
) -> bool:
    await asyncio.sleep(interval)
    return await _beat_once(beat, on_error)


async def _beat_once(beat: Beat, on_error: ErrorCallback | None) -> bool:
    """Run one beat; return whether the claim is still owned."""
    try:
        return await _resolve_beat(beat) is not False
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - a beat failure must not kill the loop
        return await _report_beat_error(on_error, exc)


async def _resolve_beat(beat: Beat) -> Any:
    owned = beat()
    if inspect.isawaitable(owned):
        owned = await owned
    return owned


async def _report_beat_error(
    on_error: ErrorCallback | None,
    exc: BaseException,
) -> bool:
    if on_error is not None:
        await _invoke_callback(on_error, exc)
    return True


async def _notify_lost(on_lost: LostCallback | None) -> None:
    if on_lost is not None:
        await _invoke_callback(on_lost)


async def _invoke_callback(callback: Callable[..., Any], *args: Any) -> None:
    """Invoke a sync or async callback; a callback failure must not kill the loop."""
    try:
        result = callback(*args)
        if inspect.isawaitable(result):
            await result
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - observability hooks are best-effort
        return


__all__ = ["HeartbeatOptions", "LeaseHeartbeat", "start_lease_heartbeat"]
