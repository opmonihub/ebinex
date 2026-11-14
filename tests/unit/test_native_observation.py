"""Synthetic clocks verify observation limits; these tests are not native evidence."""

import asyncio
from collections.abc import Callable

import pytest

from ebinex_sdk.models.readiness import ConnectionState, ReadinessSnapshot
from tools import _native_observation as observation


class SampleClient:
    is_connected = True
    readiness = ReadinessSnapshot(
        state=ConnectionState.READY,
        generation=4,
        authenticated=True,
        test_account_confirmed=True,
        stomp_connected=True,
        heartbeat_ready=True,
        clock_ready=True,
        subscriptions_ready=True,
        handshake_ready=True,
    )


class SyntheticClock:
    now = 100.0
    waits: list[float]

    def __init__(self, change: Callable[[], None] | None = None) -> None:
        self.waits = []
        self.change = change

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds
        if self.change is not None:
            self.change()


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan"), 86401])
async def test_invalid_duration_rejected_without_sampling(duration: float) -> None:
    with pytest.raises(ValueError):
        await observation.observe(SampleClient(), duration, 5)


async def test_deadline_caps_final_wait_and_synthetic_hour_never_claims_native() -> None:
    clock = SyntheticClock()
    report: dict[str, object] = {}
    await observation.observe(
        SampleClient(), 3600, 13, report=report, monotonic=clock.monotonic, sleep=clock.sleep
    )
    assert clock.waits[-1] == 12
    assert report["observed_seconds"] == 3600
    assert report["completed"] is True
    assert report["evidence"] == "synthetic"
    assert report["continuous_60_minutes"] is False


async def test_short_real_window_never_claims_hour() -> None:
    report: dict[str, object] = {}
    await observation.observe(SampleClient(), 0.001, 0.001, report=report)
    assert report["evidence"] == "native-monotonic"
    assert report["continuous_60_minutes"] is False


@pytest.mark.parametrize("interval", [0, -1, float("inf"), float("nan"), 61])
async def test_invalid_interval_rejected_without_sampling(interval: float) -> None:
    with pytest.raises(ValueError):
        await observation.observe(SampleClient(), 60, interval)


async def test_delayed_sampling_is_reported_separately_from_connection_health() -> None:
    clock = SyntheticClock()

    async def delayed_sleep(seconds: float) -> None:
        clock.now += seconds + 6

    report: dict[str, object] = {}
    await observation.observe(
        SampleClient(),
        10,
        5,
        report=report,
        monotonic=clock.monotonic,
        sleep=delayed_sleep,
    )
    assert report["observed_seconds"] == 11
    assert report["sampling_gaps"] == [{"start_seconds": 0.0, "end_seconds": 11.0}]
    assert report["unavailable_intervals"] == []
    assert report["continuous_60_minutes"] is False


async def test_unavailability_and_recovery_report_safe_relative_generation() -> None:
    client = SampleClient()
    steps = iter((False, True, True))

    def change() -> None:
        client.is_connected = next(steps)
        client.readiness = client.readiness.model_copy(update={"generation": 6})

    clock = SyntheticClock(change)
    report: dict[str, object] = {}
    await observation.observe(
        client, 15, 5, report=report, monotonic=clock.monotonic, sleep=clock.sleep
    )
    assert report["unavailable_intervals"] == [{"start_seconds": 5.0, "end_seconds": 10.0}]
    assert report["recovery_count"] == 1
    assert report["generation_changes"] == 2
    assert report["continuous_60_minutes"] is False
    samples = report["samples"]
    assert isinstance(samples, list)
    assert samples[-1]["generation_offset"] == 2


async def test_cancellation_preserves_partial_samples_and_propagates() -> None:
    entered = asyncio.Event()

    async def cancelled_sleep(seconds: float) -> None:
        entered.set()
        await asyncio.Future[None]()

    report: dict[str, object] = {}
    task = asyncio.create_task(
        observation.observe(SampleClient(), 3600, 5, report=report, sleep=cancelled_sleep)
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert report["interrupted"] is True
    assert report["completed"] is False
    assert report["continuous_60_minutes"] is False
    assert len(report["samples"]) == 1  # type: ignore[arg-type]


async def test_syncing_state_is_unavailable_even_when_individual_flags_are_true() -> None:
    client = SampleClient()
    client.readiness = client.readiness.model_copy(update={"state": ConnectionState.SYNCING})
    clock = SyntheticClock()
    report: dict[str, object] = {}
    await observation.observe(
        client, 5, 5, report=report, monotonic=clock.monotonic, sleep=clock.sleep
    )
    assert report["unavailable_intervals"] == [{"start_seconds": 0.0, "end_seconds": None}]
    samples = report["samples"]
    assert isinstance(samples, list)
    assert all(sample["query_available"] is False for sample in samples)
