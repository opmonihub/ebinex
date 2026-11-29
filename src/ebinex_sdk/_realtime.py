"""Owned realtime reader, verified query handshakes and bounded recovery.

Only read-only readiness probes are published here. This module cannot publish
an order or acquire an interaction proof.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import re
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

from ebinex_sdk._clock import BrokerClock, ClockError
from ebinex_sdk.exceptions import AuthError, TransportError
from ebinex_sdk.models import ConnState, Environment
from ebinex_sdk.protocols.sockjs import SockJSDecoder, encode_messages
from ebinex_sdk.protocols.stomp import StompDecoder, StompFrame, encode_frame
from ebinex_sdk.transports.ws import CheckedWebSocketTransport, WsTransport

if TYPE_CHECKING:
    from ebinex_sdk._context import ClientContext
    from ebinex_sdk.transports.ws import WebSocketTransport

_ORDER_READY = "/user/topic/order-ready"
_RESUME_READY = "/user/topic/resume-ready"
_CLIENT_HEARTBEAT = "5000,5000"


def negotiate_heartbeat(client: str, server: str | None) -> tuple[float, float]:
    """Return outgoing/incoming intervals in seconds per STOMP 1.2 MAX rules."""
    pairs: list[tuple[int, int]] = []
    for value in (client, server if server is not None else "0,0"):
        parts = value.split(",")
        if len(parts) != 2 or any(
            not item or not item.isascii() or not item.isdecimal() or len(item) > 12
            for item in parts
        ):
            raise TransportError("Invalid negotiated STOMP heartbeat.")
        pairs.append((int(parts[0]), int(parts[1])))
    (cx, cy), (sx, sy) = pairs
    outgoing = max(cx, sy) / 1000 if cx and sy else 0.0
    incoming = max(sx, cy) / 1000 if sx and cy else 0.0
    return outgoing, incoming


@dataclass(frozen=True)
class ReceivedEvent:
    destination: str = field(repr=False)
    body: str = field(repr=False)
    generation: int


class Realtime:
    def __init__(
        self,
        context: ClientContext,
        *,
        transport_factory: Callable[[], WebSocketTransport] | None = None,
        reconcile: Callable[[], Awaitable[bool]] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.context = context
        self.broker_clock = BrokerClock(context.config, context.clock)
        self.signal_clock = BrokerClock(context.config, context.clock)
        self.order_handler: Callable[[ReceivedEvent], bool] | None = None
        self.events: asyncio.Queue[ReceivedEvent] = asyncio.Queue(context.config.event_queue_size)
        self.event_gap = False
        self._factory = (
            transport_factory if transport_factory is not None else self._default_transport
        )
        self._reconcile = reconcile
        self._sleep = sleep
        self._jitter = jitter
        self._runner: asyncio.Task[None] | None = None
        self._stopper: asyncio.Task[None] | None = None
        self._initial: asyncio.Future[None] | None = None
        self._closed = False
        self._transport: WebSocketTransport | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._monitor_task: asyncio.Task[None] | None = None
        self._setup_task: asyncio.Task[None] | None = None
        self._gap_task: asyncio.Task[None] | None = None
        self._clock_task: asyncio.Task[None] | None = None
        self._opened: asyncio.Future[None] | None = None
        self._connected: asyncio.Future[StompFrame] | None = None
        self._receipts: dict[str, asyncio.Future[None]] = {}
        self._subscriptions: dict[str, str] = {}
        self._resume_waiter: tuple[str, asyncio.Future[None]] | None = None
        self._order_waiter: asyncio.Future[StompFrame] | None = None
        self._probe_lock = asyncio.Lock()
        self._last_received = 0.0
        self._last_sent = 0.0
        self._outgoing = self._incoming = 0.0
        self._connection_generation = 0
        self._listeners: dict[str, set[asyncio.Queue[ReceivedEvent]]] = {}
        self._consumers: set[asyncio.Task[ReceivedEvent]] = set()
        self._synchronized = False
        self._market_lock = asyncio.Lock()
        self._market_subscriptions: dict[str, tuple[str, int]] = {}
        self._market_listeners: dict[str, set[asyncio.Queue[ReceivedEvent | TransportError]]] = {}
        self._market_failed: set[asyncio.Queue[ReceivedEvent | TransportError]] = set()

    def _default_transport(self) -> WebSocketTransport:
        return WsTransport(self.context.config, self.context.http)

    @property
    def running(self) -> bool:
        return self._runner is not None and not self._runner.done()

    async def start(self) -> None:
        if self._closed or self.context.state == ConnState.CLOSED:
            raise TransportError("Realtime supervisor is closed.")
        if not self.context.readiness.authenticated:
            self._clear_ready()
            self.context.state = ConnState.AUTH_REQUIRED
            if self._runner is not None:
                self._runner.cancel()
                await asyncio.gather(self._runner, return_exceptions=True)
            raise AuthError("Realtime authentication is required.")
        if self._runner is None:
            self._initial = asyncio.get_running_loop().create_future()
            self._runner = asyncio.create_task(self._run())
        elif self._runner.done():
            if self.context.state == ConnState.AUTH_REQUIRED:
                raise AuthError("Realtime authentication is required.")
            raise TransportError("Realtime supervisor is no longer running.")
        elif self._initial is not None and self._initial.done() and not self._queries_ready():
            self._initial = asyncio.get_running_loop().create_future()
        assert self._initial is not None
        error: TransportError | None = None
        try:
            async with asyncio.timeout(self.context.config.connection_timeout):
                await asyncio.shield(self._initial)
        except TimeoutError:
            error = TransportError("Realtime query synchronization timed out.")
            await self.stop()
        except asyncio.CancelledError:
            await self.stop()
            raise
        if error is not None:
            raise error

    def _clear_ready(self) -> None:
        ctx = self.context
        ctx.stomp_connected = ctx.heartbeat_ready = ctx.clock_ready = False
        ctx.handshake_ready = ctx.subscriptions_ready = False
        ctx.reconciliation_ready = False
        self.broker_clock.invalidate()
        if self._initial is not None and self._initial.done():
            self._initial = asyncio.get_running_loop().create_future()

    def _queries_ready(self) -> bool:
        ctx = self.context
        return (
            ctx.state == ConnState.READY
            and ctx.readiness.authenticated
            and ctx.stomp_connected
            and ctx.handshake_ready
            and ctx.subscriptions_ready
            and self.broker_clock.ready
        )

    def _notify_query_ready(self) -> None:
        if self._queries_ready() and self._initial is not None and not self._initial.done():
            self._initial.set_result(None)

    async def _run(self) -> None:
        failures = 0
        while not self._closed:
            try:
                await self._connection()
            except AuthError:
                self._clear_ready()
                self.context.state = ConnState.AUTH_REQUIRED
                if self._initial is not None and not self._initial.done():
                    self._initial.set_exception(AuthError("Realtime authentication is required."))
                return
            except (Exception, asyncio.CancelledError) as error:
                owner = asyncio.current_task()
                if isinstance(error, asyncio.CancelledError) and (
                    owner is None or owner.cancelling()
                ):
                    raise
                self._clear_ready()
                if self._closed:
                    return
                self.context.state = ConnState.RECOVERING
                failures = 1 if self._synchronized else failures + 1
            finally:
                await self._cleanup_connection()
            if self._closed:
                return
            maximum = self.context.config.retry_max_delay
            base = min(
                maximum, self.context.config.retry_initial_delay * 2 ** min(failures - 1, 30)
            )
            noise = self._jitter()
            if not math.isfinite(noise):
                noise = 0.0
            noise = max(0.0, min(1.0, noise))
            delay = min(maximum, base * (1 + self.context.config.retry_jitter * noise))
            await self._sleep(delay)

    async def _connection(self) -> None:
        ctx = self.context
        self._synchronized = False
        if (
            ctx.session is None
            or not ctx.readiness.authenticated
            or ctx.account is None
            or ctx.account.environment != Environment.TEST
        ):
            raise AuthError("An authenticated TEST account is required for realtime.")
        self._clear_ready()
        ctx.generation += 1
        generation = self._connection_generation = ctx.generation
        ctx.state = ConnState.CONNECTING
        self._transport = self._factory()
        ctx.websocket = self._transport
        self._opened = asyncio.get_running_loop().create_future()
        self._connected = asyncio.get_running_loop().create_future()
        self._subscriptions.clear()
        self._last_received = self._last_sent = ctx.clock.monotonic()
        await self._transport.connect(ctx.session.access_token)
        self._reader_task = asyncio.create_task(self._reader(generation))
        self._setup_task = asyncio.create_task(self._setup(generation))
        done, _ = await asyncio.wait(
            (self._reader_task, self._setup_task),
            return_when=asyncio.FIRST_COMPLETED,
        )
        if self._reader_task in done:
            if self._reader_task.cancelled():
                raise TransportError("Realtime reader stopped during synchronization.")
            self._reader_task.result()
            raise TransportError("Realtime reader stopped during synchronization.")
        if self._setup_task.cancelled():
            raise TransportError("Realtime synchronization worker stopped.")
        self._setup_task.result()
        self._monitor_task = asyncio.create_task(self._monitor(generation))
        done, _ = await asyncio.wait(
            (self._reader_task, self._monitor_task),
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in done:
            if task.cancelled():
                raise TransportError("Realtime connection worker stopped.")
            task.result()
        raise TransportError("Realtime connection stopped.")

    async def _setup(self, generation: int) -> None:
        assert self._opened is not None and self._connected is not None
        async with asyncio.timeout(self.context.config.connection_timeout):
            await self._opened
            await self._send_frame(
                StompFrame(
                    "CONNECT",
                    {
                        "accept-version": "1.2",
                        "heart-beat": _CLIENT_HEARTBEAT,
                    },
                )
            )
            connected = await self._connected
            if connected.headers.get("version") != "1.2":
                raise TransportError("Unsupported negotiated STOMP version.")
            self._outgoing, self._incoming = negotiate_heartbeat(
                _CLIENT_HEARTBEAT,
                connected.headers.get("heart-beat"),
            )
            self.context.stomp_connected = True
            self.context.heartbeat_ready = self._incoming > 0
            self.context.state = ConnState.SYNCING
            account = self.context.account
            assert account is not None
            destinations = (
                "/user/topic/TEST",
                "/user/topic/execute",
                f"/topic/notifications:{account.id}:TEST",
                _ORDER_READY,
                _RESUME_READY,
            )
            for destination in destinations:
                await self._subscribe(destination, generation)
            self.context.subscriptions_ready = True
            await self._resume_probe()
            await self._clock_probe()
            if not self.context.clock_ready:
                raise TransportError("Broker clock is not sufficiently fresh or precise.")
            self.context.handshake_ready = True
            if self._reconcile is not None:
                self.context.reconciliation_ready = await self._reconcile_with_keepalive(generation)
                await self._ensure_fresh_clock(generation)
            else:
                self._check_generation(generation)
            self.context.state = ConnState.READY
            self._synchronized = True
            self._notify_query_ready()

    async def _heartbeat_keepalive(self, generation: int) -> None:
        interval = min(self._outgoing / 2, 1.0)
        while not self._closed:
            await asyncio.sleep(interval)
            self._check_generation(generation)
            current = self.context.clock.monotonic()
            if self._outgoing and current - self._last_sent >= self._outgoing:
                assert self._transport is not None
                await self._transport.send(encode_messages(("\n",)))
                self._last_sent = self.context.clock.monotonic()

    async def _reconcile_with_keepalive(self, generation: int) -> bool:
        assert self._reconcile is not None
        keepalive = (
            asyncio.create_task(self._heartbeat_keepalive(generation))
            if self._outgoing > 0
            else None
        )
        try:
            return await self._reconcile()
        finally:
            if keepalive is not None:
                keepalive.cancel()
                await asyncio.gather(keepalive, return_exceptions=True)

    async def _ensure_fresh_clock(self, generation: int) -> None:
        sample = self.broker_clock.snapshot()
        aging = (
            not self.broker_clock.ready
            or sample is None
            or self.context.clock.monotonic() - sample.monotonic_at
            >= self.context.config.clock_sample_ttl / 2
        )
        if aging:
            await self._clock_probe()
        self._check_generation(generation)
        self.context.clock_ready = self.broker_clock.ready
        if not self.context.clock_ready:
            raise TransportError("Broker clock is not sufficiently fresh or precise.")

    def _check_generation(self, generation: int) -> None:
        if self._closed or generation != self.context.generation:
            raise TransportError("Realtime context changed.")

    async def _send_frame(self, frame: StompFrame) -> None:
        if frame.command == "SEND" and frame.headers.get("destination") not in {
            _ORDER_READY,
            _RESUME_READY,
        }:
            raise TransportError("Realtime supervisor only publishes readiness probes.")
        if self._transport is None:
            raise TransportError("Realtime transport is unavailable.")
        await self._transport.send(encode_messages((encode_frame(frame),)))
        self._last_sent = self.context.clock.monotonic()

    async def publish_order(
        self,
        body: str,
        *,
        generation: int,
        account_id: str,
        check: Callable[[], None],
    ) -> None:
        """Publish TEST execution with a final check under the transport send lock."""
        transport = self._transport
        if not isinstance(transport, CheckedWebSocketTransport):
            raise TransportError("Execution requires atomic checked transport publication.")

        def final_check() -> None:
            self._check_generation(generation)
            account = self.context.account
            if (
                transport is not self._transport
                or account is None
                or account.id != account_id
                or not self.context.readiness.orders_ready
                or not self.context.readiness.authorization_ready
                or self.event_gap
            ):
                raise TransportError("Order publication context is no longer ready.")
            check()

        wire = encode_messages(
            (
                encode_frame(
                    StompFrame(
                        "SEND",
                        {"destination": "/user/topic/execute", "content-type": "application/json"},
                        body,
                    )
                ),
            )
        )
        await transport.send_checked(wire, final_check)
        self._last_sent = self.context.clock.monotonic()

    async def _subscribe(self, destination: str, generation: int) -> str:
        identity = uuid4().hex
        receipt = "sdk-" + uuid4().hex
        waiter = asyncio.get_running_loop().create_future()
        self._subscriptions[identity] = destination
        self._receipts[receipt] = waiter
        confirmed = False
        try:
            async with asyncio.timeout(self.context.config.request_timeout):
                await self._send_frame(
                    StompFrame(
                        "SUBSCRIBE",
                        {
                            "destination": destination,
                            "id": identity,
                            "receipt": receipt,
                            "x-account-session-generation": str(generation),
                        },
                    )
                )
                await waiter
            self._check_generation(generation)
            confirmed = True
            return identity
        finally:
            self._receipts.pop(receipt, None)
            if not confirmed:
                if destination.startswith("/topic/graph:"):
                    cleanup = asyncio.create_task(self._unsubscribe(identity, generation))
                    while not cleanup.done():
                        try:
                            await asyncio.shield(cleanup)
                        except asyncio.CancelledError:
                            continue
                        except TransportError:
                            break
                    # The original failed subscription remains the primary error.
                    if not cleanup.cancelled():
                        cleanup.exception()
                self._subscriptions.pop(identity, None)

    async def _unsubscribe(self, identity: str, generation: int) -> None:
        if (
            generation != self.context.generation
            or identity not in self._subscriptions
            or not self.context.stomp_connected
        ):
            return
        self._subscriptions.pop(identity, None)
        receipt = "sdk-" + uuid4().hex
        waiter = asyncio.get_running_loop().create_future()
        self._receipts[receipt] = waiter
        try:
            async with asyncio.timeout(self.context.config.request_timeout):
                await self._send_frame(
                    StompFrame("UNSUBSCRIBE", {"id": identity, "receipt": receipt})
                )
                await waiter
        except asyncio.CancelledError:
            owner = asyncio.current_task()
            if owner is not None and owner.cancelling():
                raise
            raise TransportError("Realtime connection ended during market unsubscribe.") from None
        except Exception:
            if self._reader_task is not None:
                self._reader_task.cancel()
            raise TransportError(
                "Market unsubscribe failed; connection recovery is required."
            ) from None
        finally:
            self._receipts.pop(receipt, None)

    async def listen_market(self, destination: str) -> AsyncGenerator[ReceivedEvent, None]:
        """Receipt-confirmed verified graph fanout; loss terminates delivery explicitly."""
        if re.fullmatch(r"/topic/graph:[A-Za-z0-9_-]+:(?:M1|M5|M15)", destination) is None:
            raise TransportError("Unsupported market stream destination.")
        queue: asyncio.Queue[ReceivedEvent | TransportError] = asyncio.Queue(
            self.context.config.event_queue_size
        )
        generation = self.context.generation
        try:
            async with self._market_lock:
                self._check_generation(generation)
                if self._closed or not self.context.stomp_connected:
                    raise TransportError("A connected realtime session is required for candles.")
                self._market_listeners.setdefault(destination, set()).add(queue)
                if destination not in self._market_subscriptions:
                    try:
                        identity = await self._subscribe(destination, generation)
                    except asyncio.CancelledError:
                        owner = asyncio.current_task()
                        if owner is not None and owner.cancelling():
                            raise
                        raise TransportError(
                            "Realtime connection ended during M1 subscription."
                        ) from None
                    except Exception:
                        raise TransportError(
                            "Market subscription failed or receipt timed out."
                        ) from None
                    self._market_subscriptions[destination] = (identity, generation)
            while True:
                event = await queue.get()
                if isinstance(event, TransportError):
                    raise event
                self._check_generation(generation)
                yield event
        finally:
            cleanup = asyncio.create_task(self._release_market(destination, queue))
            cancelled = False
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancelled = True
            cleanup.result()
            if cancelled:
                raise asyncio.CancelledError

    async def _release_market(
        self, destination: str, queue: asyncio.Queue[ReceivedEvent | TransportError]
    ) -> None:
        async with self._market_lock:
            queues = self._market_listeners.get(destination)
            if queues is None:
                return
            queues.discard(queue)
            self._market_failed.discard(queue)
            if queues:
                return
            self._market_listeners.pop(destination, None)
            subscription = self._market_subscriptions.pop(destination, None)
            if subscription is not None:
                await self._unsubscribe(*subscription)

    async def _resume_probe(self) -> None:
        nonce = uuid4().hex
        waiter = asyncio.get_running_loop().create_future()
        self._resume_waiter = (nonce, waiter)
        try:
            await self._send_frame(
                StompFrame("SEND", {"destination": _RESUME_READY}, json.dumps({"nonce": nonce}))
            )
            async with asyncio.timeout(self.context.config.request_timeout):
                await waiter
        finally:
            self._resume_waiter = None

    async def _clock_probe(self) -> None:
        async with self._probe_lock:
            waiter = asyncio.get_running_loop().create_future()
            self._order_waiter = waiter
            sent_at = self.context.clock.monotonic()
            try:
                await self._send_frame(StompFrame("SEND", {"destination": _ORDER_READY}, "{}"))
                async with asyncio.timeout(self.context.config.request_timeout):
                    frame = await waiter
                received_at = self.context.clock.monotonic()
                wall = self.context.clock.utcnow()
                payload = json.loads(frame.body, parse_float=Decimal)
                value = payload.get("serverTime")
                if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
                    raise TransportError("Invalid broker time sample.")
                timestamp = float(value) / 1000
                if not math.isfinite(timestamp):
                    raise TransportError("Invalid broker time sample.")
                self.broker_clock.record_sample(
                    datetime.fromtimestamp(timestamp, UTC),
                    sent_at=sent_at,
                    received_at=received_at,
                    wall_received_at=wall,
                )
                self.context.clock_ready = self.broker_clock.ready
                self.signal_clock.record_sample(
                    datetime.fromtimestamp(timestamp, UTC),
                    sent_at=sent_at,
                    received_at=received_at,
                    wall_received_at=wall,
                )
                self._notify_query_ready()
            except (ValueError, OverflowError, ClockError):
                self.context.clock_ready = False
                self.broker_clock.invalidate()
                raise TransportError("Invalid broker time sample.") from None
            finally:
                self._order_waiter = None

    async def _reader(self, generation: int) -> None:
        assert self._transport is not None
        sockjs, stomp = SockJSDecoder(), StompDecoder()
        while not self._closed:
            raw = await self._transport.receive()
            self._check_generation(generation)
            self._last_received = self.context.clock.monotonic()
            for packet in sockjs.feed(raw):
                if packet.kind == "open":
                    if self._opened is None or self._opened.done():
                        raise TransportError("Unexpected SockJS open packet.")
                    self._opened.set_result(None)
                elif packet.kind == "close":
                    raise TransportError("SockJS connection closed.")
                elif packet.kind == "messages":
                    for message in packet.messages:
                        for event in stomp.feed(message):
                            if isinstance(event, StompFrame):
                                self._dispatch(event, generation)

    def _dispatch(self, frame: StompFrame, generation: int) -> None:
        if generation != self.context.generation or self._closed:
            return
        if frame.command == "CONNECTED":
            if self._connected is None or self._connected.done():
                raise TransportError("Unexpected STOMP CONNECTED frame.")
            self._connected.set_result(frame)
            return
        if frame.command == "ERROR":
            raise TransportError("STOMP server reported an error.")
        if frame.command == "RECEIPT":
            waiter = self._receipts.get(frame.headers.get("receipt-id", ""))
            if waiter is not None and not waiter.done():
                waiter.set_result(None)
            return
        if frame.command != "MESSAGE":
            raise TransportError("Unexpected server STOMP command.")
        destination = frame.headers.get("destination")
        subscription = frame.headers.get("subscription", "")
        if self._subscriptions.get(subscription) != destination:
            return
        wire_generation = frame.headers.get("x-account-session-generation")
        if wire_generation is not None and wire_generation != str(generation):
            return
        if destination in {_ORDER_READY, _RESUME_READY}:
            try:
                payload = json.loads(frame.body)
            except (ValueError, RecursionError):
                raise TransportError("Invalid readiness message.") from None
            if not isinstance(payload, dict):
                raise TransportError("Invalid readiness message.")
            if destination == _RESUME_READY:
                if self._resume_waiter is not None:
                    nonce, waiter = self._resume_waiter
                    if payload.get("nonce") == nonce and not waiter.done():
                        waiter.set_result(None)
            elif (
                self._order_waiter is not None
                and not self._order_waiter.done()
                and payload.get("event") == "order_channel_ready"
            ):
                self._order_waiter.set_result(frame)
            return
        assert destination is not None
        if destination in self._market_listeners:
            event = ReceivedEvent(destination, frame.body, generation)
            for market_queue in self._market_listeners.get(destination, ()):
                if market_queue in self._market_failed:
                    continue
                if market_queue.full():
                    while not market_queue.empty():
                        market_queue.get_nowait()
                    market_queue.put_nowait(
                        TransportError("M1 candle buffer overflow; stream has a gap.")
                    )
                    self._market_failed.add(market_queue)
                else:
                    market_queue.put_nowait(event)
            return
        try:
            event = ReceivedEvent(destination, frame.body, generation)
            consumed = self.order_handler(event) if self.order_handler is not None else False
            if not consumed:
                self.events.put_nowait(event)
            for queue in self._listeners.get(destination, ()):
                queue.put_nowait(event)
        except asyncio.QueueFull:
            self.event_gap = True
            self.context.reconciliation_ready = False
            self.context.state = ConnState.SYNCING
            if self._reconcile is not None and (self._gap_task is None or self._gap_task.done()):
                self._gap_task = asyncio.create_task(self._recover_gap(generation))

    async def _recover_gap(self, generation: int) -> None:
        assert self._reconcile is not None
        try:
            result = await self._reconcile()
            self._check_generation(generation)
            self.context.reconciliation_ready = result
            if result:
                await self._ensure_fresh_clock(generation)
                self._drain_events()
                self.event_gap = False
                self.context.state = ConnState.READY
                self._notify_query_ready()
        except Exception:
            self.context.reconciliation_ready = False

    async def _monitor(self, generation: int) -> None:
        interval = min(
            value
            for value in (
                self._incoming / 2 if self._incoming else 1,
                self._outgoing / 2 if self._outgoing else 1,
                self.context.config.clock_sample_ttl / 4,
                1.0,
            )
            if value > 0
        )
        while not self._closed:
            await asyncio.sleep(interval)
            self._check_generation(generation)
            current = self.context.clock.monotonic()
            if not self.context.readiness.authenticated:
                raise AuthError("Realtime authentication expired.")
            if self._incoming and current - self._last_received > self._incoming * 1.5:
                raise TransportError("Realtime heartbeat lease expired.")
            self.context.heartbeat_ready = self._incoming > 0
            self.context.clock_ready = self.broker_clock.ready
            if self._clock_task is not None and self._clock_task.done():
                self._clock_task.result()
                self._clock_task = None
            if self._outgoing and current - self._last_sent >= self._outgoing:
                assert self._transport is not None
                await self._transport.send(encode_messages(("\n",)))
                self._last_sent = self.context.clock.monotonic()
            sample = self.broker_clock.snapshot()
            if (
                sample is None
                or current - sample.monotonic_at >= self.context.config.clock_sample_ttl / 2
            ):
                if self._clock_task is None:
                    self._clock_task = asyncio.create_task(self._clock_probe())

    async def receive_event(self) -> ReceivedEvent:
        return await self._receive_queue(self.events)

    async def _receive_queue(self, queue: asyncio.Queue[ReceivedEvent]) -> ReceivedEvent:
        if self._closed:
            raise TransportError("Realtime supervisor is closed.")
        while True:
            if self.event_gap:
                raise TransportError("Realtime event gap requires authoritative reconciliation.")
            task = asyncio.create_task(queue.get())
            self._consumers.add(task)
            try:
                event = await task
                if self.event_gap:
                    raise TransportError(
                        "Realtime event gap requires authoritative reconciliation."
                    )
                if event.generation == self.context.generation:
                    return event
            finally:
                self._consumers.discard(task)

    async def listen(self, destination: str) -> AsyncIterator[ReceivedEvent]:
        """Local fanout only: never create a guessed network subscription."""
        if self._closed or destination not in self._subscriptions.values():
            raise TransportError("Realtime destination is not subscribed.")
        queue: asyncio.Queue[ReceivedEvent] = asyncio.Queue(self.context.config.event_queue_size)
        listeners = self._listeners.setdefault(destination, set())
        listeners.add(queue)
        try:
            while not self._closed:
                yield await self._receive_queue(queue)
        finally:
            listeners.discard(queue)
            if not listeners:
                self._listeners.pop(destination, None)

    async def _cleanup_connection(self) -> None:
        for queues in self._market_listeners.values():
            for queue in queues:
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(TransportError("Realtime connection ended; M1 stream has a gap."))
                self._market_failed.add(queue)
        self._market_subscriptions.clear()
        tasks = [
            task
            for task in (
                self._reader_task,
                self._setup_task,
                self._monitor_task,
                self._gap_task,
                self._clock_task,
            )
            if task is not None
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._reader_task = self._setup_task = self._monitor_task = self._gap_task = None
        self._clock_task = None
        for waiter in self._receipts.values():
            waiter.cancel()
        self._receipts.clear()
        self._subscriptions.clear()
        self._drain_events()
        transport, self._transport = self._transport, None
        if transport is not None:
            try:
                await transport.close()
            except Exception:
                pass
            else:
                if self.context.websocket is transport:
                    self.context.websocket = None

    def _drain_events(self) -> None:
        while not self.events.empty():
            self.events.get_nowait()
        for queues in self._listeners.values():
            for queue in queues:
                while not queue.empty():
                    queue.get_nowait()

    async def _stop(self) -> None:
        self._closed = True
        self._clear_ready()
        self.context.state = ConnState.CLOSED
        if self._runner is not None:
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)
        await self._cleanup_connection()
        consumers = tuple(self._consumers)
        for task in consumers:
            task.cancel()
        if consumers:
            await asyncio.gather(*consumers, return_exceptions=True)
        self._listeners.clear()
        self._market_listeners.clear()
        self._market_failed.clear()
        if self._initial is not None and not self._initial.done():
            self._initial.cancel()

    async def stop(self) -> None:
        if self._stopper is None:
            self._stopper = asyncio.create_task(self._stop())
        cancelled = False
        while not self._stopper.done():
            try:
                await asyncio.shield(self._stopper)
            except asyncio.CancelledError:
                cancelled = True
        self._stopper.result()
        if cancelled:
            raise asyncio.CancelledError
