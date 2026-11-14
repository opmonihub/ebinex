"""Sanitized, bounded monitoring for the manual read-only native query probe."""

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from ebinex_sdk.models.readiness import ConnectionState, ReadinessSnapshot


class QueryClient(Protocol):
    @property
    def is_connected(self) -> bool: ...

    @property
    def readiness(self) -> ReadinessSnapshot: ...


async def observe(
    client: QueryClient,
    duration: float,
    interval: float,
    *,
    report: dict[str, object] | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    checkpoint: Callable[[], None] | None = None,
) -> None:
    if not math.isfinite(duration) or not 0 < duration <= 86400:
        raise ValueError("Observation duration must be finite, positive, and at most 86400 seconds")
    if not math.isfinite(interval) or not 0 < interval <= 60:
        raise ValueError("Sample interval must be finite, positive, and at most 60 seconds")
    output = report if report is not None else {}
    native = monotonic is time.monotonic and sleep is asyncio.sleep
    started = monotonic()
    deadline = started + duration
    samples: list[dict[str, object]] = []
    unavailable: list[dict[str, float | None]] = []
    sampling_gaps: list[dict[str, float]] = []
    initial_generation = client.readiness.generation
    last_generation = initial_generation
    generation_changes = 0
    recovery_count = 0
    outage: dict[str, float | None] | None = None
    previous_elapsed = 0.0
    elapsed = 0.0
    output.update(
        evidence="native-monotonic" if native else "synthetic",
        requested_seconds=duration,
        sample_interval_seconds=interval,
        samples=samples,
        unavailable_intervals=unavailable,
        sampling_gaps=sampling_gaps,
        continuous_60_minutes=False,
        completed=False,
        interrupted=False,
    )
    try:
        while True:
            now = monotonic()
            elapsed = max(0.0, now - started)
            snapshot = client.readiness
            available = all(
                (
                    snapshot.state == ConnectionState.READY,
                    client.is_connected,
                    snapshot.authenticated,
                    snapshot.test_account_confirmed,
                    snapshot.heartbeat_ready,
                    snapshot.clock_ready,
                    snapshot.subscriptions_ready,
                    snapshot.handshake_ready,
                )
            )
            if samples and elapsed - previous_elapsed > interval * 2:
                sampling_gaps.append({"start_seconds": previous_elapsed, "end_seconds": elapsed})
            if not available and outage is None:
                outage = {"start_seconds": elapsed, "end_seconds": None}
                unavailable.append(outage)
            elif available and outage is not None:
                outage["end_seconds"] = elapsed
                outage = None
                recovery_count += 1
            generation_changes += max(0, snapshot.generation - last_generation)
            last_generation = snapshot.generation
            samples.append(
                {
                    "elapsed_seconds": elapsed,
                    "connected": client.is_connected,
                    "state": snapshot.state.value,
                    "generation_offset": snapshot.generation - initial_generation,
                    "authenticated": snapshot.authenticated,
                    "test_account_confirmed": snapshot.test_account_confirmed,
                    "heartbeat_ready": snapshot.heartbeat_ready,
                    "clock_ready": snapshot.clock_ready,
                    "subscriptions_ready": snapshot.subscriptions_ready,
                    "handshake_ready": snapshot.handshake_ready,
                    "orders_ready": snapshot.orders_ready,
                    "query_available": available,
                }
            )
            output.update(
                observed_seconds=elapsed,
                generation_changes=generation_changes,
                recovery_count=recovery_count,
                completed=now >= deadline,
            )
            if checkpoint is not None:
                checkpoint()
            if now >= deadline:
                break
            previous_elapsed = elapsed
            await sleep(min(interval, deadline - now))
    except asyncio.CancelledError:
        output["interrupted"] = True
        output["completed"] = False
        raise
    finally:
        # A requested hour or injected clock is never native evidence of an hour.
        output["continuous_60_minutes"] = bool(
            native
            and output["completed"]
            and elapsed >= 3600
            and not unavailable
            and not sampling_gaps
            and not generation_changes
        )
        if checkpoint is not None:
            checkpoint()
