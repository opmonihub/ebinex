"""Synthetic, offline supervisor tests. Fake traffic is never broker evidence."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from ebinex_sdk import Account, AuthError, Config, Environment, Session
from ebinex_sdk._context import ClientContext
from ebinex_sdk.models import ConnState
from ebinex_sdk.protocols import stomp


class FakeClock:
    def __init__(self) -> None:
        self.elapsed = 100.0
        self.wall = datetime(2026, 11, 14, 10, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.elapsed

    def utcnow(self) -> datetime:
        return self.wall

    def advance(self, seconds: float) -> None:
        self.elapsed += seconds
        self.wall += timedelta(seconds=seconds)


class FakeTransport:
    def __init__(self, *, heartbeat: str = "5000,5000", ready: bool = True) -> None:
        self.incoming: asyncio.Queue[str | BaseException] = asyncio.Queue()
        self.frames: list[stomp.StompFrame] = []
        self.heartbeat = heartbeat
        self.answer_ready = ready
        self.closed = False
        self.readers = 0
        self.max_readers = 0
        self.subscriptions: dict[str, str] = {}

    async def connect(self, token: object) -> None:
        self.incoming.put_nowait("o")

    def emit(self, frame: stomp.StompFrame) -> None:
        self.incoming.put_nowait("a" + json.dumps([stomp.encode_frame(frame)]))

    def message(self, destination: str, body: dict[str, Any], **headers: str) -> None:
        self.emit(
            stomp.StompFrame(
                "MESSAGE",
                {
                    "destination": destination,
                    "subscription": self.subscriptions[destination],
                    "message-id": "synthetic-message",
                    **headers,
                },
                json.dumps(body),
            )
        )

    async def send(self, message: str) -> None:
        for value in json.loads(message):
            for frame in stomp.decode_frames(value):
                self.frames.append(frame)
                if frame.command == "CONNECT":
                    self.emit(
                        stomp.StompFrame(
                            "CONNECTED",
                            {
                                "version": "1.2",
                                "heart-beat": self.heartbeat,
                            },
                        )
                    )
                elif frame.command == "SUBSCRIBE":
                    destination = frame.headers["destination"]
                    self.subscriptions[destination] = frame.headers["id"]
                    self.emit(stomp.StompFrame("RECEIPT", {"receipt-id": frame.headers["receipt"]}))
                elif frame.command == "SEND":
                    destination = frame.headers["destination"]
                    payload = json.loads(frame.body)
                    if destination == "/user/topic/order-ready" and self.answer_ready:
                        self.message(
                            destination,
                            {
                                "event": "order_channel_ready",
                                "serverTime": 1794650400000,
                                **({"nonce": payload["nonce"]} if "nonce" in payload else {}),
                            },
                        )
                    elif destination == "/user/topic/resume-ready":
                        self.message(destination, {"nonce": payload["nonce"]})

    async def receive(self) -> str:
        self.readers += 1
        self.max_readers = max(self.readers, self.max_readers)
        try:
            result = await self.incoming.get()
            if isinstance(result, BaseException):
                raise result
            return result
        finally:
            self.readers -= 1

    async def close(self) -> None:
        self.closed = True


def context(**options: Any) -> ClientContext:
    ctx = ClientContext(Config(**options), clock=FakeClock())
    ctx.session = Session(access_token="synthetic-token")
    ctx.account = Account(id="synthetic-account", environment=Environment.TEST)
    return ctx


async def spin_until(condition: Any) -> None:
    for _ in range(100):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("Supervisor did not reach the expected synthetic state")


async def test_start_synchronizes_queries_with_one_reader_but_no_order_authorization() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    assert ctx.stomp_connected
    assert ctx.handshake_ready
    assert ctx.subscriptions_ready
    assert ctx.clock_ready
    assert ctx.state == ConnState.READY
    assert not ctx.readiness.orders_ready
    assert transport.max_readers == 1
    sends = [frame for frame in transport.frames if frame.command == "SEND"]
    assert {frame.headers["destination"] for frame in sends} <= {
        "/user/topic/order-ready",
        "/user/topic/resume-ready",
    }
    await supervisor.stop()
    assert not ctx.stomp_connected
    assert transport.closed
    assert not supervisor.running


async def test_missing_handshake_times_out_and_cleans_tasks_and_socket() -> None:
    from ebinex_sdk import TransportError
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(connection_timeout=0.02), FakeTransport(ready=False)
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    with pytest.raises(TransportError):
        await supervisor.start()
    assert transport.closed
    assert not supervisor.running
    assert not ctx.handshake_ready
    assert transport.readers == 0


async def test_dispatch_is_scoped_to_current_subscription_and_generation() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    transport.message(
        "/user/topic/TEST",
        {"event": "synthetic"},
        **{"x-account-session-generation": str(ctx.generation - 1)},
    )
    transport.message("/user/topic/TEST", {"event": "current"})
    event = await asyncio.wait_for(supervisor.receive_event(), 1)
    assert json.loads(event.body) == {"event": "current"}
    assert event.generation == ctx.generation
    assert event.destination == "/user/topic/TEST"
    assert "current" not in repr(event)
    await supervisor.stop()


async def test_order_event_overflow_removes_readiness_and_requires_reconciliation() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(event_queue_size=1), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    ctx.reconciliation_ready = True
    for event in ("first", "second"):
        transport.message("/user/topic/TEST", {"event": event})
    await spin_until(lambda: supervisor.event_gap)
    assert not ctx.reconciliation_ready
    assert not ctx.readiness.orders_ready
    assert supervisor.events.qsize() <= 1
    await supervisor.stop()


async def test_disconnect_recovers_with_new_generation_and_restores_subscriptions() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context()
    transports = [FakeTransport(), FakeTransport()]
    supplied = iter(transports)
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        await asyncio.sleep(0)

    async def reconcile() -> bool:
        return True

    supervisor = Realtime(
        ctx,
        transport_factory=lambda: next(supplied),
        sleep=sleep,
        reconcile=reconcile,
        jitter=lambda: 0,
    )
    await supervisor.start()
    generation = ctx.generation
    transports[0].incoming.put_nowait(OSError("synthetic-private"))
    await spin_until(lambda: ctx.generation > generation and ctx.state == ConnState.READY)
    assert delays and delays[0] > 0
    assert transports[0].closed
    assert set(transports[1].subscriptions) == set(transports[0].subscriptions)
    assert ctx.reconciliation_ready
    await supervisor.stop()


async def test_cancelled_transport_reader_recovers_without_cancelling_supervisor() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context()
    transports = [FakeTransport(), FakeTransport()]
    supplied = iter(transports)

    async def backoff(delay: float) -> None:
        await asyncio.sleep(0)

    supervisor = Realtime(ctx, transport_factory=lambda: next(supplied), sleep=backoff)
    try:
        await supervisor.start()
        generation = ctx.generation
        # Concrete transport.close cancels its recv child, which cancels the
        # reader worker without any cancellation of the supervisor owner.
        transports[0].incoming.put_nowait(asyncio.CancelledError())
        await spin_until(lambda: ctx.generation > generation and ctx.state == ConnState.READY)
        assert supervisor.running
        assert transports[0].closed
    finally:
        await supervisor.stop()


async def test_cancelled_transport_open_recovers_without_cancelling_supervisor() -> None:
    from ebinex_sdk._realtime import Realtime

    class CancelledOpen(FakeTransport):
        async def connect(self, token: object) -> None:
            raise asyncio.CancelledError()

    transports = [CancelledOpen(), FakeTransport()]
    supplied = iter(transports)

    async def backoff(delay: float) -> None:
        await asyncio.sleep(0)

    supervisor = Realtime(
        context(connection_timeout=0.05), transport_factory=lambda: next(supplied), sleep=backoff
    )
    try:
        await supervisor.start()
        assert supervisor.running
        assert transports[0].closed
        assert transports[1].max_readers == 1
    finally:
        await supervisor.stop()


async def test_authentication_failure_stops_retries_and_preserves_intervention_state() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context()
    calls = 0

    class Refused(FakeTransport):
        async def connect(self, token: object) -> None:
            raise AuthError("synthetic-private")

    def factory() -> FakeTransport:
        nonlocal calls
        calls += 1
        return Refused()

    supervisor = Realtime(ctx, transport_factory=factory)
    with pytest.raises(AuthError):
        await supervisor.start()
    assert calls == 1
    assert ctx.state == ConnState.AUTH_REQUIRED
    assert not supervisor.running
    await supervisor.stop()


async def test_cancelled_start_and_stop_during_backoff_leave_no_reconnect() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport(ready=False)
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    pending = asyncio.create_task(supervisor.start())
    await spin_until(lambda: bool(transport.frames))
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert transport.closed
    assert not supervisor.running


async def test_destination_listeners_receive_independent_bounded_copies() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    first, second = supervisor.listen("/user/topic/TEST"), supervisor.listen("/user/topic/TEST")
    first_read, second_read = asyncio.create_task(anext(first)), asyncio.create_task(anext(second))
    await asyncio.sleep(0)
    transport.message("/user/topic/TEST", {"event": "fanout"})
    assert (await asyncio.wait_for(first_read, 1)).body == (
        await asyncio.wait_for(second_read, 1)
    ).body
    assert json.loads((await supervisor.receive_event()).body) == {"event": "fanout"}
    await first.aclose()
    await second.aclose()
    await supervisor.stop()


async def test_stop_releases_pending_event_consumers() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    reader = asyncio.create_task(supervisor.receive_event())
    await asyncio.sleep(0)
    await supervisor.stop()
    assert reader.done()
    with pytest.raises(asyncio.CancelledError):
        await reader


async def test_stop_during_backoff_cancels_wait_without_extra_connection() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    entered = asyncio.Event()
    calls = 0

    def factory() -> FakeTransport:
        nonlocal calls
        calls += 1
        return transport

    async def sleep(delay: float) -> None:
        entered.set()
        await asyncio.Event().wait()

    supervisor = Realtime(ctx, transport_factory=factory, sleep=sleep)
    await supervisor.start()
    transport.incoming.put_nowait(OSError("synthetic"))
    await entered.wait()
    await supervisor.stop()
    await asyncio.sleep(0)
    assert calls == 1
    assert not supervisor.running


async def test_negotiated_silence_removes_readiness_and_starts_recovery() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    entered = asyncio.Event()

    async def sleep(delay: float) -> None:
        entered.set()
        await asyncio.Event().wait()

    supervisor = Realtime(ctx, transport_factory=lambda: transport, sleep=sleep)
    await supervisor.start()
    ctx.clock.advance(8)
    await asyncio.wait_for(entered.wait(), 2)
    assert not ctx.stomp_connected
    assert not ctx.heartbeat_ready
    assert ctx.state == ConnState.RECOVERING
    await supervisor.stop()


async def test_correlations_are_removed_after_missing_receipt_timeout() -> None:
    from ebinex_sdk import TransportError
    from ebinex_sdk._realtime import Realtime

    ctx = context(connection_timeout=0.03, request_timeout=0.01)

    class NoReceipt(FakeTransport):
        async def send(self, message: str) -> None:
            if "SUBSCRIBE" not in message:
                await super().send(message)

    transport = NoReceipt()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    with pytest.raises(TransportError):
        await supervisor.start()
    assert not supervisor._receipts
    assert transport.closed


async def test_silent_clock_probe_does_not_delay_heartbeat_failure() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(clock_sample_ttl=2), FakeTransport()
    recovering = asyncio.Event()

    async def backoff(delay: float) -> None:
        recovering.set()
        await asyncio.Event().wait()

    supervisor = Realtime(ctx, transport_factory=lambda: transport, sleep=backoff)
    await supervisor.start()
    transport.answer_ready = False
    ctx.clock.advance(1.1)
    await asyncio.sleep(0.6)  # Start the sample refresh, which never receives a response.
    ctx.clock.advance(7)
    await asyncio.wait_for(recovering.wait(), 1)
    assert not ctx.stomp_connected
    await supervisor.stop()


async def test_unknown_resume_nonce_cannot_complete_sync() -> None:
    from ebinex_sdk import TransportError
    from ebinex_sdk._realtime import Realtime

    class WrongNonce(FakeTransport):
        def message(self, destination: str, body: dict[str, Any], **headers: str) -> None:
            if destination == "/user/topic/resume-ready":
                body = {"nonce": "stale"}
            super().message(destination, body, **headers)

    transport = WrongNonce()
    supervisor = Realtime(context(connection_timeout=0.02), transport_factory=lambda: transport)
    with pytest.raises(TransportError):
        await supervisor.start()
    assert transport.closed


async def test_overflow_is_explicit_to_consumers() -> None:
    from ebinex_sdk import TransportError
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(event_queue_size=1), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    for value in ("first", "lost"):
        transport.message("/user/topic/TEST", {"event": value})
    await spin_until(lambda: supervisor.event_gap)
    with pytest.raises(TransportError):
        await supervisor.receive_event()
    await supervisor.stop()


async def test_continuous_network_failures_have_positive_capped_backoff() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context(retry_initial_delay=0.1, retry_max_delay=0.2)
    delays: list[float] = []
    blocked = asyncio.Event()

    class Refused(FakeTransport):
        async def connect(self, token: object) -> None:
            raise OSError("synthetic-private")

    async def sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) >= 4:
            blocked.set()
            await asyncio.Event().wait()
        await asyncio.sleep(0)

    supervisor = Realtime(ctx, transport_factory=Refused, sleep=sleep, jitter=lambda: 0)
    starting = asyncio.create_task(supervisor.start())
    await blocked.wait()
    assert delays == [0.1, 0.2, 0.2, 0.2]
    await supervisor.stop()
    with pytest.raises(asyncio.CancelledError):
        await starting


async def test_heartbeat_is_sent_only_after_negotiated_idle_interval() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    heartbeat = asyncio.Event()
    raw_messages: list[str] = []
    original_send = transport.send

    async def record(message: str) -> None:
        raw_messages.append(message)
        if json.loads(message) == ["\n"]:
            heartbeat.set()
        await original_send(message)

    transport.send = record
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    assert not heartbeat.is_set()
    ctx.clock.advance(5)
    transport.incoming.put_nowait("h")
    await asyncio.wait_for(heartbeat.wait(), 2)
    assert any(json.loads(message) == ["\n"] for message in raw_messages)
    await supervisor.stop()


async def test_old_subscription_identity_is_ignored_after_reconnect() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context()
    transports = [FakeTransport(), FakeTransport()]
    supply = iter(transports)

    async def sleep(delay: float) -> None:
        await asyncio.sleep(0)

    supervisor = Realtime(ctx, transport_factory=lambda: next(supply), sleep=sleep)
    await supervisor.start()
    old_identity = transports[0].subscriptions["/user/topic/TEST"]
    generation = ctx.generation
    transports[0].incoming.put_nowait(OSError())
    await spin_until(lambda: ctx.generation > generation and ctx.state == ConnState.READY)
    transports[1].emit(
        stomp.StompFrame(
            "MESSAGE",
            {
                "destination": "/user/topic/TEST",
                "subscription": old_identity,
            },
            '{"event":"old"}',
        )
    )
    transports[1].message("/user/topic/TEST", {"event": "new"})
    assert json.loads((await supervisor.receive_event()).body) == {"event": "new"}
    await supervisor.stop()


async def test_authoritative_gap_reconciliation_flushes_stale_buffer_before_ready() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(event_queue_size=1), FakeTransport()
    resolved = asyncio.Event()
    calls = 0

    async def reconcile() -> bool:
        nonlocal calls
        calls += 1
        if calls > 1:
            await resolved.wait()
        return True

    supervisor = Realtime(ctx, transport_factory=lambda: transport, reconcile=reconcile)
    await supervisor.start()
    transport.message("/user/topic/TEST", {"event": "old"})
    transport.message("/user/topic/TEST", {"event": "lost"})
    await spin_until(lambda: supervisor.event_gap)
    assert not ctx.reconciliation_ready
    resolved.set()
    await spin_until(lambda: not supervisor.event_gap)
    assert ctx.reconciliation_ready
    assert supervisor.events.empty()
    transport.message("/user/topic/TEST", {"event": "fresh"})
    assert json.loads((await supervisor.receive_event()).body) == {"event": "fresh"}
    await supervisor.stop()


async def test_repeated_start_waits_for_recovery_instead_of_returning_old_success() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context()
    first, second = FakeTransport(), FakeTransport(ready=False)
    supplied = iter((first, second))

    async def sleep(delay: float) -> None:
        await asyncio.sleep(0)

    supervisor = Realtime(ctx, transport_factory=lambda: next(supplied), sleep=sleep)
    await supervisor.start()
    first.incoming.put_nowait(OSError())
    await spin_until(lambda: bool(second.frames))
    resumed = asyncio.create_task(supervisor.start())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not resumed.done()
    await spin_until(
        lambda: any(
            frame.command == "SEND"
            and frame.headers.get("destination") == "/user/topic/order-ready"
            for frame in second.frames
        )
    )
    second.message(
        "/user/topic/order-ready",
        {
            "event": "order_channel_ready",
            "serverTime": 1794650400000,
        },
    )
    await asyncio.wait_for(resumed, 1)
    assert ctx.state == ConnState.READY
    await supervisor.stop()


async def test_start_after_auth_expiration_cannot_return_prior_success() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    ctx.session = Session(
        access_token="synthetic-token",
        expires_at=ctx.clock.utcnow() - timedelta(seconds=1),
    )
    with pytest.raises(AuthError):
        await supervisor.start()
    assert not ctx.stomp_connected
    assert not ctx.handshake_ready
    assert not ctx.clock_ready
    await supervisor.stop()


async def test_stop_waits_for_cleanup_despite_repeated_cancellation() -> None:
    from ebinex_sdk._realtime import Realtime

    entered, release = asyncio.Event(), asyncio.Event()

    class SlowClose(FakeTransport):
        async def close(self) -> None:
            entered.set()
            await release.wait()
            await super().close()

    ctx, transport = context(), SlowClose()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    await supervisor.start()
    stopping = asyncio.create_task(supervisor.stop())
    await entered.wait()
    stopping.cancel()
    await asyncio.sleep(0)
    stopping.cancel()
    await asyncio.sleep(0)
    assert not stopping.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await stopping
    assert transport.closed
    assert not supervisor.running
    assert transport.readers == 0


async def test_supervisor_cannot_start_a_context_closed_before_it_was_created() -> None:
    from ebinex_sdk import TransportError
    from ebinex_sdk._realtime import Realtime

    ctx, transport = context(), FakeTransport()
    ctx.state = ConnState.CLOSED
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    with pytest.raises(TransportError):
        await supervisor.start()
    assert not supervisor.running
    assert not transport.frames
    assert ctx.state == ConnState.CLOSED
    await supervisor.stop()


async def test_context_close_does_not_close_supervisor_owned_socket_twice() -> None:
    from ebinex_sdk._realtime import Realtime

    class SingleClose(FakeTransport):
        close_count = 0

        async def close(self) -> None:
            self.close_count += 1
            if self.close_count > 1:
                raise RuntimeError("Already closed")
            await super().close()

    ctx, transport = context(), SingleClose()
    supervisor = Realtime(ctx, transport_factory=lambda: transport)
    ctx._realtime = supervisor
    await supervisor.start()
    await ctx.close()
    assert transport.close_count == 1
    assert ctx.websocket is None


def test_heartbeat_directional_negotiation_and_invalid_values() -> None:
    from ebinex_sdk import TransportError
    from ebinex_sdk._realtime import negotiate_heartbeat

    assert negotiate_heartbeat("5000,5000", "10000,2000") == (5.0, 10.0)
    assert negotiate_heartbeat("0,5000", "10000,0") == (0.0, 10.0)
    assert negotiate_heartbeat("5000,5000", None) == (0.0, 0.0)
    for value in ("-1,5", "NaN,1", "5", "1,2,3", "1.2,3"):
        with pytest.raises(TransportError):
            negotiate_heartbeat("5000,5000", value)


async def test_slow_reconcile_refreshes_expired_clock_and_resolves_initial() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context(clock_sample_ttl=10.0, connection_timeout=5.0)
    clock = ctx.clock
    assert isinstance(clock, FakeClock)

    class DynamicClockTransport(FakeTransport):
        async def send(self, message: str) -> None:
            for value in json.loads(message):
                for frame in stomp.decode_frames(value):
                    self.frames.append(frame)
                    if (
                        frame.command == "SEND"
                        and frame.headers["destination"] == "/user/topic/order-ready"
                    ):
                        payload = json.loads(frame.body)
                        self.message(
                            "/user/topic/order-ready",
                            {
                                "event": "order_channel_ready",
                                "serverTime": int(clock.utcnow().timestamp() * 1000),
                                **({"nonce": payload["nonce"]} if "nonce" in payload else {}),
                            },
                        )
                        continue
            # Handle CONNECT / SUBSCRIBE / resume-ready via parent without duplicating order-ready
            filtered = [
                value
                for value in json.loads(message)
                if not any(
                    f.command == "SEND" and f.headers["destination"] == "/user/topic/order-ready"
                    for f in stomp.decode_frames(value)
                )
            ]
            if filtered:
                await super().send(json.dumps(filtered))

    transport = DynamicClockTransport()

    async def slow_reconcile() -> bool:
        clock.advance(15.0)
        return True

    supervisor = Realtime(ctx, transport_factory=lambda: transport, reconcile=slow_reconcile)
    try:
        await supervisor.start()
        assert ctx.state == ConnState.READY
        assert ctx.clock_ready is True
        assert supervisor.broker_clock.ready is True
        assert ctx.reconciliation_ready is True
        order_ready_sends = [
            f
            for f in transport.frames
            if f.command == "SEND" and f.headers["destination"] == "/user/topic/order-ready"
        ]
        assert len(order_ready_sends) >= 2
    finally:
        await supervisor.stop()


async def test_slow_reconcile_sends_stomp_heartbeats_while_running() -> None:
    from ebinex_sdk._realtime import Realtime

    ctx = context(clock_sample_ttl=10.0, connection_timeout=5.0)
    clock = ctx.clock
    assert isinstance(clock, FakeClock)

    class HeartbeatRecordingTransport(FakeTransport):
        def __init__(self) -> None:
            super().__init__(heartbeat="50,50")
            self.raw_sent: list[str] = []

        async def send(self, message: str) -> None:
            self.raw_sent.append(message)
            if message == '["\\n"]':
                return
            await super().send(message)

    transport = HeartbeatRecordingTransport()

    async def slow_reconcile() -> bool:
        clock.advance(6.0)
        await asyncio.sleep(1.1)
        return True

    supervisor = Realtime(ctx, transport_factory=lambda: transport, reconcile=slow_reconcile)
    try:
        await supervisor.start()
        assert ctx.state == ConnState.READY
        assert any(msg == '["\\n"]' for msg in transport.raw_sent)
    finally:
        await supervisor.stop()
