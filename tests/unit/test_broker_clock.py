"""Pure clock samples and fixed deadlines, using an explicitly synthetic clock."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

import pytest

from ebinex_sdk import ClientConfig, OrderDeadlineError, OrderTiming


@dataclass
class FakeClock:
    elapsed: float = 100.4
    wall: datetime = datetime(2026, 11, 14, 10, 0, 0, 400000, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.elapsed

    def utcnow(self) -> datetime:
        return self.wall

    def advance(self, seconds: float) -> None:
        self.elapsed += seconds
        self.wall += timedelta(seconds=seconds)


def test_authoritative_sample_uses_midpoint_rtt_and_monotonic_propagation() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    sample = broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    assert sample.monotonic_at == pytest.approx(100.2)
    assert sample.uncertainty == pytest.approx(0.2)
    assert broker.now() == datetime(2026, 11, 14, 10, 0, 10, 200000, tzinfo=UTC)
    clock.advance(2)
    assert broker.now() == datetime(2026, 11, 14, 10, 0, 12, 200000, tzinfo=UTC)
    assert broker.ready


def test_absent_or_explicitly_invalidated_source_blocks_deadlines() -> None:
    from ebinex_sdk._broker_clock import BrokerClock, BrokerClockUnavailableError

    broker = BrokerClock(ClientConfig(), FakeClock())
    assert broker.snapshot() is None
    assert not broker.ready
    with pytest.raises(BrokerClockUnavailableError):
        broker.deadline()
    broker.record_sample(
        datetime(2026, 11, 14, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=broker.clock.utcnow(),
    )
    broker.invalidate()
    assert not broker.ready


@pytest.mark.parametrize("delay", [9.8, 10, 11])
def test_sample_age_counts_transit_and_processing_delay(delay: float) -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(clock_sample_ttl=10), clock)
    clock.advance(delay)
    broker.record_sample(
        datetime(2026, 11, 14, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=datetime(2026, 11, 14, 10, 0, 0, 400000, tzinfo=UTC),
    )
    assert broker.snapshot() is None
    assert not broker.ready


def test_excessive_uncertainty_blocks_clock_until_a_fresh_sample() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(clock_uncertainty_budget=0.1), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    assert not broker.ready
    broker.record_sample(
        datetime(2026, 11, 14, 10, tzinfo=UTC),
        sent_at=100.3,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    assert broker.ready


@pytest.mark.parametrize(
    "sent,received",
    [(-1, 0), (101, 100), (100, 101), (float("nan"), 100.4), (100, float("inf"))],
)
def test_impossible_or_nonfinite_delays_fail_closed(sent: float, received: float) -> None:
    from ebinex_sdk._broker_clock import BrokerClock, BrokerClockUnavailableError

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    with pytest.raises(BrokerClockUnavailableError):
        broker.record_sample(
            datetime(2026, 11, 14, 10, tzinfo=UTC),
            sent_at=sent,
            received_at=received,
            wall_received_at=clock.wall,
        )
    assert not broker.ready


@pytest.mark.parametrize("field", ["server_time", "wall_received_at"])
def test_naive_samples_are_rejected_without_echoing_input(field: str) -> None:
    from ebinex_sdk._broker_clock import BrokerClock, BrokerClockUnavailableError

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    values = {"server_time": clock.wall, "wall_received_at": clock.wall}
    values[field] = datetime(2026, 11, 14, 10)
    with pytest.raises(BrokerClockUnavailableError) as caught:
        broker.record_sample(sent_at=100, received_at=100.4, **values)
    assert "2026" not in str(caught.value)


def test_deadline_fixes_target_and_accounts_for_all_margins() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    deadline = broker.deadline()
    assert deadline.entry_at == datetime(2026, 11, 14, 10, 1, tzinfo=UTC)
    assert deadline.expires_at == pytest.approx(144)
    assert deadline.remaining(clock) == pytest.approx(43.6)
    clock.advance(44)
    assert deadline.entry_at == datetime(2026, 11, 14, 10, 1, tzinfo=UTC)
    assert deadline.remaining(clock) == 0
    assert deadline.expired(clock)


def test_explicit_valid_until_can_only_shorten_the_deadline() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    timing = OrderTiming(
        signal_id="private-signal",
        entry_at=datetime(2026, 11, 14, 7, 1, tzinfo=timezone(timedelta(hours=-3))),
        valid_until=datetime(2026, 11, 14, 10, 0, 30, tzinfo=UTC),
    )
    deadline = broker.deadline(timing)
    assert deadline.expires_at == pytest.approx(119)
    assert deadline.signal_id == "private-signal"
    assert "private-signal" not in repr(deadline)


@pytest.mark.parametrize("minute", [0, 2])
def test_explicit_target_must_match_next_m1_on_receipt(minute: int) -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    with pytest.raises(OrderDeadlineError):
        broker.deadline(
            OrderTiming(
                signal_id="s",
                entry_at=datetime(2026, 11, 14, 10, minute, tzinfo=UTC),
            )
        )


def test_expired_window_does_not_roll_to_the_following_candle() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 54, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    with pytest.raises(OrderDeadlineError):
        broker.deadline()


@pytest.mark.parametrize("jump", [-3600, 3600])
def test_wall_jump_invalidates_sample_but_cannot_extend_existing_deadline(jump: int) -> None:
    from ebinex_sdk._broker_clock import BrokerClock, BrokerClockUnavailableError

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    deadline = broker.deadline()
    clock.advance(2)
    clock.wall += timedelta(seconds=jump)
    assert not broker.ready
    assert deadline.remaining(clock) == pytest.approx(41.6)
    with pytest.raises(BrokerClockUnavailableError):
        broker.deadline()
    clock.wall -= timedelta(seconds=jump)
    assert not broker.ready  # Restoring wall time must not revive an invalid lease.


def test_uncertainty_straddling_minute_boundary_cannot_choose_another_candle() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 9, 59, 59, 900000, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    # Estimate is 10:00:00.1 +/- .2 s; the actual next candle is ambiguous.
    assert broker.ready
    with pytest.raises(OrderDeadlineError):
        broker.deadline()


def test_sample_lease_expires_and_monotonic_regression_cannot_revive_it() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(clock_sample_ttl=1), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    assert broker.ready
    clock.advance(1)
    assert not broker.ready
    clock.advance(-1)
    assert not broker.ready


def test_monotonic_regression_invalidates_a_current_sample() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    clock.advance(1)
    assert broker.ready
    clock.advance(-0.1)
    assert not broker.ready


def test_validity_later_than_cutoff_never_extends_the_deadline() -> None:
    from ebinex_sdk._broker_clock import BrokerClock

    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 0, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    deadline = broker.deadline(
        OrderTiming(
            signal_id="s",
            entry_at=datetime(2026, 11, 14, 10, 1, tzinfo=UTC),
            valid_until=datetime(2026, 11, 14, 10, 2, tzinfo=UTC),
        )
    )
    assert deadline.expires_at == pytest.approx(144)
