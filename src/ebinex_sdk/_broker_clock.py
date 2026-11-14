"""Pure broker-time estimation and fixed, monotonic OPTION deadlines.

Samples must come from an authoritative source validated by the caller. This
module neither fetches time nor interprets a local timestamp as broker evidence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import OrderDeadlineError, OrderError
from ebinex_sdk.models import BrokerClockEstimate, OrderTiming

if TYPE_CHECKING:
    from ebinex_sdk._context import Clock


class BrokerClockUnavailableError(OrderError):
    """No current, sufficiently precise broker-time sample is available."""

    def __init__(self) -> None:
        super().__init__("A fresh, trustworthy broker clock is required before dispatch.")


@dataclass(frozen=True)
class EntryDeadline:
    entry_at: datetime
    expires_at: float
    signal_id: str = field(repr=False)

    def remaining(self, clock: Clock) -> float:
        """Wall time is intentionally never consulted after the deadline is fixed."""
        current = clock.monotonic()
        if not math.isfinite(current) or current < 0:
            raise BrokerClockUnavailableError()
        return max(0.0, self.expires_at - current)

    def expired(self, clock: Clock) -> bool:
        return self.remaining(clock) <= 0


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise BrokerClockUnavailableError()
    return value.astimezone(UTC)


class BrokerClock:
    def __init__(self, config: ClientConfig, clock: Clock) -> None:
        self.config = config
        self.clock = clock
        self._sample: BrokerClockEstimate | None = None
        self._received_at = 0.0
        self._wall_received_at: datetime | None = None
        self._last_observed = 0.0

    def invalidate(self) -> None:
        self._sample = None
        self._wall_received_at = None

    def record_sample(
        self,
        server_time: datetime,
        *,
        sent_at: float,
        received_at: float,
        wall_received_at: datetime,
    ) -> BrokerClockEstimate:
        """Anchor a broker timestamp at the request midpoint with RTT/2 uncertainty.

        The wall timestamp was captured at receipt, not when processing this call.
        Delayed delivery therefore consumes the sample's TTL instead of renewing it.
        """
        self.invalidate()
        try:
            current = self.clock.monotonic()
            if (
                not all(math.isfinite(value) for value in (sent_at, received_at, current))
                or not 0 <= sent_at <= received_at <= current
            ):
                raise BrokerClockUnavailableError()
            server_time = _utc(server_time)
            wall_received_at = _utc(wall_received_at)
            uncertainty = (received_at - sent_at) / 2
            midpoint = sent_at + uncertainty
            sample = BrokerClockEstimate(
                server_time=server_time,
                sampled_at=wall_received_at - timedelta(seconds=uncertainty),
                monotonic_at=midpoint,
                uncertainty=uncertainty,
            )
        except (ValueError, OverflowError):
            raise BrokerClockUnavailableError() from None
        self._sample = sample
        self._received_at = received_at
        self._wall_received_at = wall_received_at
        self._last_observed = received_at
        return sample

    def _observation(self) -> tuple[BrokerClockEstimate, float] | None:
        sample, wall_received = self._sample, self._wall_received_at
        if sample is None or wall_received is None:
            return None
        try:
            current = self.clock.monotonic()
            wall = _utc(self.clock.utcnow())
            if (
                not math.isfinite(current)
                or current < self._last_observed
                or current >= sample.monotonic_at + self.config.clock_sample_ttl
                or sample.uncertainty > self.config.clock_uncertainty_budget
            ):
                self.invalidate()
                return None
            expected_wall = wall_received + timedelta(seconds=current - self._received_at)
            if abs((wall - expected_wall).total_seconds()) > self.config.clock_uncertainty_budget:
                self.invalidate()
                return None
            self._last_observed = current
            return sample, current
        except (BrokerClockUnavailableError, ValueError, OverflowError):
            self.invalidate()
            return None

    def snapshot(self) -> BrokerClockEstimate | None:
        """Return the immutable sample anchor only while its lease is trustworthy."""
        observation = self._observation()
        return observation[0] if observation is not None else None

    @property
    def ready(self) -> bool:
        return self.snapshot() is not None

    def now(self) -> datetime:
        observation = self._observation()
        if observation is None:
            raise BrokerClockUnavailableError()
        sample, current = observation
        try:
            return sample.server_time + timedelta(seconds=current - sample.monotonic_at)
        except OverflowError:
            self.invalidate()
            raise BrokerClockUnavailableError() from None

    def deadline(
        self, timing: OrderTiming | None = None, *, timeframe: str = "M1"
    ) -> EntryDeadline:
        """Fix one server-aligned target; supporting a clock frame never authorizes orders."""
        intervals = {"M1": 60, "M5": 300, "M15": 900}
        if timeframe not in intervals:
            raise OrderDeadlineError("Unsupported OPTION deadline timeframe.")
        interval = intervals[timeframe]
        observation = self._observation()
        if observation is None:
            raise BrokerClockUnavailableError()
        sample, current = observation
        try:
            broker_now = sample.server_time + timedelta(seconds=current - sample.monotonic_at)
            uncertainty = timedelta(seconds=sample.uncertainty)

            def floor(value: datetime) -> datetime:
                return value.replace(
                    minute=(value.minute // (interval // 60)) * (interval // 60),
                    second=0,
                    microsecond=0,
                )

            earliest = floor(broker_now - uncertainty)
            latest = floor(broker_now + uncertainty)
            if earliest != latest:
                raise OrderDeadlineError("Clock uncertainty makes the next candle ambiguous.")
            target = floor(broker_now) + timedelta(seconds=interval)
            if timing is not None and timing.entry_at != target:
                raise OrderDeadlineError("Signal target must be the next candle at receipt.")
            closing = target - timedelta(seconds=self.config.entry_cutoff)
            if timing is not None and timing.valid_until is not None:
                closing = min(closing, timing.valid_until)
            remaining = (
                (closing - broker_now).total_seconds()
                - self.config.transport_budget
                - sample.uncertainty
            )
            expires_at = current + remaining
            if remaining <= 0 or not math.isfinite(expires_at):
                raise OrderDeadlineError("The fixed target's dispatch window has expired.")
        except OverflowError:
            self.invalidate()
            raise BrokerClockUnavailableError() from None
        return EntryDeadline(
            entry_at=target,
            expires_at=expires_at,
            signal_id=timing.signal_id if timing is not None else uuid4().hex,
        )
