"""Synthetic offline M1 traffic; these tests are not native broker evidence."""

import asyncio
import json
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from ebinex_sdk import TransportError
from ebinex_sdk._realtime import RealtimeSupervisor
from ebinex_sdk.services.market import CandleGapError, MarketService
from tests.unit.test_realtime import FakeTransport, context, spin_until


class MarketTransport(FakeTransport):
    async def send(self, message: str) -> None:
        await super().send(message)
        # The fake transport's ordinary subscriptions already acknowledge SUBSCRIBE.
        frame = self.frames[-1]
        if frame.command == "UNSUBSCRIBE":
            from ebinex_sdk.protocols.stomp import StompFrame

            self.emit(StompFrame("RECEIPT", {"receipt-id": frame.headers["receipt"]}))


def trade(timestamp: int = 1794618660000, **values: Any) -> dict[str, Any]:
    return {
        "data": {
            "event": "trade",
            "payload": {
                "t": timestamp,
                "o": "10.10",
                "h": "11",
                "l": "9",
                "c": "10.2",
                "v": "0.3",
                **values,
            },
        }
    }


async def setup(**options: Any) -> tuple[MarketService, RealtimeSupervisor, MarketTransport]:
    ctx, transport = context(**options), MarketTransport()
    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    return MarketService(ctx.config, context=ctx), supervisor, transport


async def test_connection_loss_during_subscribe_is_a_gap_not_consumer_cancellation() -> None:
    class MissingReceipt(MarketTransport):
        async def send(self, message: str) -> None:
            from ebinex_sdk.protocols.stomp import decode_frames

            frame = decode_frames(json.loads(message)[0])[0]
            if frame.command == "SUBSCRIBE" and frame.headers["destination"].startswith(
                "/topic/graph:"
            ):
                self.frames.append(frame)
                self.subscriptions[frame.headers["destination"]] = frame.headers["id"]
            else:
                await super().send(message)

    ctx, transport = context(retry_initial_delay=10, retry_max_delay=10), MissingReceipt()
    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    stream = MarketService(ctx.config, context=ctx).stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.incoming.put_nowait(OSError())
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
        assert not supervisor._market_listeners
    finally:
        await supervisor.stop()


async def test_unsubscribe_send_is_bounded_even_when_transport_stalls() -> None:
    release = asyncio.Event()

    class StalledUnsubscribe(MarketTransport):
        async def send(self, message: str) -> None:
            if "UNSUBSCRIBE" in message:
                await release.wait()
            await super().send(message)

    ctx, transport = context(request_timeout=0.02), StalledUnsubscribe()
    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    stream = MarketService(ctx.config, context=ctx).stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    closing: asyncio.Task[None] | None = None
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await pending
        closing = asyncio.create_task(stream.aclose())
        done, _ = await asyncio.wait({closing}, timeout=0.2)
        assert closing in done, "UNSUBSCRIBE transport send exceeded the cleanup budget"
        with pytest.raises(TransportError):
            await closing
    finally:
        release.set()
        if closing is not None:
            await asyncio.gather(closing, return_exceptions=True)
        await supervisor.stop()


async def test_connection_loss_during_unsubscribe_preserves_consumer_cancellation_semantics() -> (
    None
):
    entered = asyncio.Event()

    class LostReceipt(MarketTransport):
        async def send(self, message: str) -> None:
            if "UNSUBSCRIBE" in message:
                entered.set()
                return
            await super().send(message)

    ctx, transport = context(retry_initial_delay=10, retry_max_delay=10), LostReceipt()
    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    stream = MarketService(ctx.config, context=ctx).stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await pending
        closing = asyncio.create_task(stream.aclose())
        await entered.wait()
        transport.incoming.put_nowait(OSError())
        with pytest.raises(TransportError):
            await asyncio.wait_for(closing, 1)
        assert not supervisor._market_listeners
        assert not supervisor._receipts
    finally:
        await supervisor.stop()


async def test_stream_waiting_for_subscription_lock_never_publishes_with_stale_generation() -> None:
    from ebinex_sdk.models import ConnectionState

    ctx = context()
    transports = [MarketTransport(), MarketTransport()]
    supply = iter(transports)

    async def backoff(delay: float) -> None:
        await asyncio.sleep(0)

    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: next(supply), sleep=backoff)
    ctx._realtime = supervisor
    await supervisor.start()
    stream = MarketService(ctx.config, context=ctx).stream_candles("BTCUSDX", "M1")
    await supervisor._market_lock.acquire()
    pending = asyncio.create_task(anext(stream))
    try:
        await asyncio.sleep(0)
        generation = ctx.generation
        transports[0].incoming.put_nowait(OSError())
        await spin_until(lambda: ctx.generation > generation and ctx.state == ConnectionState.READY)
        supervisor._market_lock.release()
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
        assert not any(
            frame.command == "SUBSCRIBE"
            and frame.headers["destination"].startswith("/topic/graph:")
            for frame in transports[1].frames
        )
        assert not supervisor._market_listeners
    finally:
        if supervisor._market_lock.locked():
            supervisor._market_lock.release()
        await supervisor.stop()


async def subscribed(transport: MarketTransport, symbol: str = "BTCUSDX") -> None:
    await spin_until(lambda: f"/topic/graph:{symbol}:M1" in transport.subscriptions)
    await asyncio.sleep(0)


async def test_stream_projects_updates_and_unsubscribes_without_extra_reader() -> None:
    market, supervisor, transport = await setup()
    stream = market.stream_candles("BTCUSDX", "M1")
    try:
        pending = asyncio.create_task(anext(stream))
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        candle = await asyncio.wait_for(pending, 1)
        assert candle.timestamp == datetime(2026, 11, 14, 1, 11, tzinfo=UTC)
        assert (candle.symbol, candle.timeframe, candle.open, candle.volume) == (
            "BTCUSDX",
            "M1",
            Decimal("10.10"),
            Decimal("0.3"),
        )
        assert supervisor.events.empty()  # Chart updates cannot fill the order queue.
        assert transport.max_readers == 1
        await stream.aclose()
        assert [frame.command for frame in transport.frames].count("UNSUBSCRIBE") == 1
        assert not supervisor._receipts
    finally:
        await supervisor.stop()


async def test_stream_shares_subscription_and_isolates_symbols() -> None:
    market, supervisor, transport = await setup()
    streams = [market.stream_candles(symbol, "M1") for symbol in ("BTCUSDX", "BTCUSDX", "ETHUSDX")]
    pending = [asyncio.create_task(anext(stream)) for stream in streams]
    try:
        await subscribed(transport, "ETHUSDX")
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        assert (await asyncio.wait_for(pending[0], 1)).symbol == "BTCUSDX"
        assert (await asyncio.wait_for(pending[1], 1)).symbol == "BTCUSDX"
        assert not pending[2].done()
        assert (
            sum(
                frame.command == "SUBSCRIBE"
                and frame.headers["destination"] == "/topic/graph:BTCUSDX:M1"
                for frame in transport.frames
            )
            == 1
        )
        await streams[0].aclose()
        assert not any(frame.command == "UNSUBSCRIBE" for frame in transport.frames)
        transport.message("/topic/graph:ETHUSDX:M1", trade())
        assert (await asyncio.wait_for(pending[2], 1)).symbol == "ETHUSDX"
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for stream in streams:
            await stream.aclose()
        await supervisor.stop()


@pytest.mark.parametrize(
    "values", [{"t": True}, {"t": 1794618660001}, {"c": "NaN"}, {"v": "-1"}, {"h": "1"}]
)
async def test_stream_rejects_invalid_trade_values(values: dict[str, Any]) -> None:
    market, supervisor, transport = await setup()
    stream = market.stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade(**values))
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
    finally:
        await supervisor.stop()


async def test_stream_reports_missing_minutes_and_retains_actual_candles() -> None:
    market, supervisor, transport = await setup()
    stream = market.stream_candles("BTCUSDX", "M1")
    try:
        first = asyncio.create_task(anext(stream))
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await first
        following = asyncio.create_task(anext(stream))
        transport.message("/topic/graph:BTCUSDX:M1", trade(1794618780000))
        with pytest.raises(CandleGapError) as caught:
            await following
        assert len(caught.value.candles) == 2
        assert caught.value.gaps == (
            (datetime(2026, 11, 14, 1, 12, tzinfo=UTC), datetime(2026, 11, 14, 1, 12, tzinfo=UTC)),
        )
    finally:
        await stream.aclose()
        await supervisor.stop()


async def test_cancelled_stream_removes_subscription_and_waiters() -> None:
    market, supervisor, transport = await setup()
    stream = market.stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert any(frame.command == "UNSUBSCRIBE" for frame in transport.frames)
        assert not supervisor._receipts
    finally:
        await supervisor.stop()


async def test_disconnect_wakes_stream_with_explicit_gap() -> None:
    market, supervisor, transport = await setup(retry_initial_delay=10, retry_max_delay=10)
    stream = market.stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.incoming.put_nowait(OSError("synthetic failure"))
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
    finally:
        await supervisor.stop()
        with suppress(asyncio.CancelledError, TransportError):
            await pending


async def test_slow_stream_reports_local_overflow_without_losing_order_readiness() -> None:
    market, supervisor, transport = await setup(event_queue_size=1)
    stream = market.stream_candles("BTCUSDX", "M1")
    try:
        pending = asyncio.create_task(anext(stream))
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await pending
        transport.message("/topic/graph:BTCUSDX:M1", trade(c="10.3"))
        transport.message("/topic/graph:BTCUSDX:M1", trade(c="10.4"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        with pytest.raises(TransportError):
            await anext(stream)
        assert not supervisor.event_gap
    finally:
        await stream.aclose()
        await supervisor.stop()


@pytest.mark.parametrize(
    "symbol,timeframe", [("BTCUSDX:injected", "M1"), ("BTCUSDX", "H1"), ("", "M1")]
)
async def test_stream_validates_before_subscribing(symbol: str, timeframe: str) -> None:
    market, supervisor, transport = await setup()
    try:
        with pytest.raises(TransportError):
            await anext(market.stream_candles(symbol, timeframe))
        assert not any(
            "/topic/graph:" in frame.headers.get("destination", "") for frame in transport.frames
        )
    finally:
        await supervisor.stop()


async def test_stream_waits_for_subscription_receipt_before_yielding() -> None:
    from ebinex_sdk.protocols.stomp import StompFrame

    class DelayedReceipt(MarketTransport):
        receipt = ""

        async def send(self, message: str) -> None:
            from ebinex_sdk.protocols.stomp import decode_frames

            frames = decode_frames(json.loads(message)[0])
            frame = frames[0]
            if frame.command == "SUBSCRIBE" and frame.headers["destination"].startswith(
                "/topic/graph:"
            ):
                self.frames.append(frame)
                self.subscriptions[frame.headers["destination"]] = frame.headers["id"]
                self.receipt = frame.headers["receipt"]
            else:
                await super().send(message)

    ctx, transport = context(), DelayedReceipt()
    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    stream = MarketService(ctx.config, context=ctx).stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await asyncio.sleep(0)
        assert not pending.done()
        transport.emit(StompFrame("RECEIPT", {"receipt-id": "wrong-receipt"}))
        await asyncio.sleep(0)
        assert not pending.done()
        transport.emit(StompFrame("RECEIPT", {"receipt-id": transport.receipt}))
        assert (await asyncio.wait_for(pending, 1)).symbol == "BTCUSDX"
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        await stream.aclose()
        await supervisor.stop()


async def test_stream_can_restart_after_generation_loss_and_ignores_old_identity() -> None:
    from ebinex_sdk.models import ConnectionState
    from ebinex_sdk.protocols.stomp import StompFrame

    ctx = context()
    transports = [MarketTransport(), MarketTransport()]
    supply = iter(transports)

    async def backoff(delay: float) -> None:
        await asyncio.sleep(0)

    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: next(supply), sleep=backoff)
    ctx._realtime = supervisor
    market = MarketService(ctx.config, context=ctx)
    await supervisor.start()
    first = market.stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(first))
    try:
        await subscribed(transports[0])
        old_identity = transports[0].subscriptions["/topic/graph:BTCUSDX:M1"]
        generation = ctx.generation
        transports[0].incoming.put_nowait(OSError())
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
        await spin_until(lambda: ctx.generation > generation and ctx.state == ConnectionState.READY)
        assert not supervisor._market_listeners
        second = market.stream_candles("BTCUSDX", "M1")
        following = asyncio.create_task(anext(second))
        await subscribed(transports[1])
        transports[1].emit(
            StompFrame(
                "MESSAGE",
                {"destination": "/topic/graph:BTCUSDX:M1", "subscription": old_identity},
                '{"data":{"event":"trade","payload":{}}}',
            )
        )
        transports[1].message(
            "/topic/graph:BTCUSDX:M1", trade(), **{"x-account-session-generation": str(generation)}
        )
        transports[1].message("/topic/graph:BTCUSDX:M1", trade())
        assert (await asyncio.wait_for(following, 1)).open == Decimal("10.10")
        await second.aclose()
        assert transports[0].closed
    finally:
        await first.aclose()
        await supervisor.stop()


async def test_stream_deduplicates_identical_updates_and_preserves_changed_current_candle() -> None:
    market, supervisor, transport = await setup()
    stream = market.stream_candles("BTCUSDX", "M1")
    try:
        pending = asyncio.create_task(anext(stream))
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await pending
        following = asyncio.create_task(anext(stream))
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await asyncio.sleep(0)
        assert not following.done()
        transport.message("/topic/graph:BTCUSDX:M1", trade(c="10.30"))
        assert (await asyncio.wait_for(following, 1)).close == Decimal("10.30")
    finally:
        await stream.aclose()
        await supervisor.stop()


@pytest.mark.parametrize(
    "body",
    [
        {"data": {"event": "trade", "payload": []}},
        {"payload": {}},
        {"data": {"event": "trade", "symbol": "OTHER", "payload": trade()["data"]["payload"]}},
    ],
)
async def test_stream_rejects_invalid_envelope_and_mismatched_symbol(body: dict[str, Any]) -> None:
    market, supervisor, transport = await setup()
    stream = market.stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", body)
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
    finally:
        await supervisor.stop()


async def test_failed_unsubscribe_recovers_connection_instead_of_leaking_remote_subscription() -> (
    None
):
    class BrokenUnsubscribe(MarketTransport):
        async def send(self, message: str) -> None:
            if "UNSUBSCRIBE" in message:
                raise OSError("synthetic-private-transport-detail")
            await super().send(message)

    ctx, transport = context(retry_initial_delay=10, retry_max_delay=10), BrokenUnsubscribe()
    supervisor = RealtimeSupervisor(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    stream = MarketService(ctx.config, context=ctx).stream_candles("BTCUSDX", "M1")
    pending = asyncio.create_task(anext(stream))
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        await pending
        with pytest.raises(TransportError) as caught:
            await stream.aclose()
        assert "synthetic-private" not in str(caught.value)
        await spin_until(lambda: transport.closed)
        assert not supervisor._receipts
        assert not supervisor._market_listeners
    finally:
        await supervisor.stop()
