"""Single-owner, durable TEST execution. Ambiguous attempts are never republished."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from ebinex_sdk._clock import EntryDeadline
from ebinex_sdk._realtime import ReceivedEvent
from ebinex_sdk.exceptions import (
    OrderConflictError,
    OrderDeadlineError,
    OrderError,
    OrderUnknownError,
    ScheduleMismatchError,
    ScheduleUnverifiedError,
    StorageError,
    TransportError,
)
from ebinex_sdk.models import Correlation, Environment, Order, OrderRequest, Timing
from ebinex_sdk.models.readiness import ConnState
from ebinex_sdk.services._accounts import authentication_headers
from ebinex_sdk.services._history import TERMINAL_STATUSES, merge_orders
from ebinex_sdk.services._wire import (
    OPTION_DURATION,
    build_option_payload,
    parse_default_asset,
    parse_order_event,
    validate_option_schedule,
)
from ebinex_sdk.services.accounts import AccountService
from ebinex_sdk.services.market import MarketService
from ebinex_sdk.storage import JournalEntry, StorageBinding, Store

if TYPE_CHECKING:
    from ebinex_sdk.services.orders import OrderService


@dataclass(frozen=True)
class Metrics:
    """Counters and elapsed milliseconds only; no account, order or signal identities."""

    dispatches: int = 0
    acknowledgments: int = 0
    settlements: int = 0
    unknown: int = 0
    deadlines: int = 0
    recoveries: int = 0
    recovery_ms: int = 0
    dispatch_ack_ms: int = 0
    startup_ms: int = 0
    readiness_ms: int = 0
    deadline_remaining_ms: int = 0
    settlement_ms: int = 0
    refused: int = 0
    reconciled: int = 0
    cleanup_failures: int = 0


@dataclass
class _Flight:
    intent_hash: str
    task: asyncio.Task[Order]


class Executor:
    def __init__(self, service: OrderService) -> None:
        self.service = service
        self.context = service._context
        self.market = MarketService(service._config, context=self.context)
        self.accounts = AccountService(service._config, context=self.context)
        self._flights: dict[str, _Flight] = {}
        self._records: dict[str, JournalEntry] = {}
        self._by_client: dict[str, str] = {}
        self._orders: OrderedDict[str, Order] = OrderedDict()
        self._waiters: dict[str, asyncio.Event] = {}
        self._events: asyncio.Queue[Order] = asyncio.Queue(service._config.event_queue_size)
        self._worker: asyncio.Task[None] | None = None
        self._update_lock = asyncio.Lock()
        # The broker can reject overlapping account-level submit transactions.
        # Hold admission through authoritative acceptance, not just socket write.
        self._submission_lock = asyncio.Lock()
        self._submission_epoch = 0
        self._journal_failed = False
        self._closed = False
        self._metrics: dict[str, int] = {}
        self._dispatched_at: dict[str, float] = {}
        self._event_error = False
        self._binding: StorageBinding | None = None
        self._closer: asyncio.Task[None] | None = None
        self._wire_asset: str | None = None
        self._wire_asset_scope: tuple[int, str, int] | None = None

    @property
    def metrics(self) -> Metrics:
        return Metrics(**self._metrics)

    def _metric(self, name: str, value: int = 1, *, total: bool = True) -> None:
        self._metrics[name] = self._metrics.get(name, 0) + value if total else value

    def install(self) -> None:
        if not self.service._config.enable_test_orders:
            return
        if self._worker is None:
            self._worker = asyncio.create_task(self._consume())
        supervisor = self.context.realtime
        supervisor.order_handler = self.offer
        supervisor._reconcile = self.recover

    def _storage(self) -> tuple[Store, StorageBinding]:
        store, binding = self.context.journal_storage, self.context._auth_binding
        if store is None or binding is None:
            raise StorageError("Execution requires protected storage with a verified TEST binding.")
        if self._binding != binding:
            self._records.clear()
            self._by_client.clear()
            self._orders.clear()
            self._waiters.clear()
            self._binding = binding
        return store, binding

    def offer(self, event: ReceivedEvent) -> bool:
        account = self.context.account
        if account is None or event.generation != self.context.generation:
            return False
        order = parse_order_event(event.body, destination=event.destination, account_id=account.id)
        if order is None or order.client_order_id not in self._by_client:
            return False
        self._events.put_nowait(order)  # Overflow propagates to the supervisor's gap handling.
        return True

    async def _consume(self) -> None:
        while True:
            order = await self._events.get()
            try:
                await self.ingest(order)
            except Exception:
                self._event_error = True
                self.context.reconciliation_ready = False
                supervisor = self.context.realtime
                if supervisor._reader_task is not None:
                    supervisor._reader_task.cancel()

    async def ingest(self, order: Order) -> Order:
        async with self._update_lock:
            signal = self._by_client.get(order.client_order_id or "")
            if signal is None:
                return self._orders.get(order.id, order)
            entry = self._records[signal]
            store, binding = self._storage()
            if order.account_id != binding.account_id or order.request != entry.request:
                raise TransportError("Authoritative order does not match its durable intent.")
            if entry.broker_order_id is not None and entry.broker_order_id != order.id:
                raise TransportError("Authoritative order has a conflicting broker identity.")
            previous = self._orders.get(order.id) or entry.order_snapshot
            if (
                entry.state == "TERMINAL"
                and previous is None
                and order.status not in TERMINAL_STATUSES
            ):
                raise TransportError(
                    "Legacy terminal journal requires authoritative terminal reconciliation."
                )
            # A later message may omit schedule fields; retain verified facts, never invent them.
            projected = order.model_copy(
                update={
                    "intended_entry_at": entry.intended_entry_at,
                    "correlation": Correlation(
                        signal_id=entry.signal_id,
                        client_order_id=entry.client_order_id,
                        generation=entry.generation,
                    ),
                    "accepted_entry_at": order.accepted_entry_at
                    or (previous.accepted_entry_at if previous else None),
                    "accepted_duration": order.accepted_duration
                    or (previous.accepted_duration if previous else None),
                }
            )
            merged = merge_orders((previous,) if previous is not None else (), (projected,))[0]
            terminal = merged.status in TERMINAL_STATUSES
            updated = entry.model_copy(
                update={
                    "state": "TERMINAL" if terminal else "ACCEPTED",
                    "broker_order_id": merged.id,
                    "accepted_entry_at": merged.accepted_entry_at,
                    "accepted_duration": merged.accepted_duration,
                    "order_snapshot": merged,
                }
            )
            try:
                await store.write_journal(binding, updated)
            except StorageError:
                self._fail_journal()
                raise
            self._records[signal] = updated
            self._orders[merged.id] = merged
            self._orders.move_to_end(merged.id)
            # The journal remains authoritative; this read cache is bounded.
            while len(self._orders) > self.service._config.event_queue_size:
                self._orders.popitem(last=False)
            if previous is None:
                self._metric("acknowledgments")
                sent = self._dispatched_at.pop(signal, None)
                if sent is not None:
                    self._metric(
                        "dispatch_ack_ms",
                        round((self.context.clock.monotonic() - sent) * 1000),
                        total=False,
                    )
            if terminal and (previous is None or previous.status not in TERMINAL_STATUSES):
                self._metric("settlements")
                self._metric(
                    "settlement_ms",
                    max(
                        0,
                        round(
                            (self.context.clock.utcnow() - entry.intended_entry_at).total_seconds()
                            * 1000
                        ),
                    ),
                    total=False,
                )
            self._waiters.setdefault(signal, asyncio.Event()).set()
            return merged

    def cached(self, order_id: str) -> Order | None:
        cached = self._orders.get(order_id)
        if cached is not None:
            return cached
        return next(
            (
                entry.order_snapshot
                for entry in self._records.values()
                if entry.broker_order_id == order_id and entry.order_snapshot is not None
            ),
            None,
        )

    def _accepted(self, entry: JournalEntry) -> Order | None:
        if entry.broker_order_id is not None:
            return self._orders.get(entry.broker_order_id) or entry.order_snapshot
        return None

    @staticmethod
    def _intent(request: OrderRequest, entry_at: str) -> str:
        canonical: dict[str, Any] = {
            "version": 1,
            "request": request.model_dump(mode="json"),
            "entry_at": entry_at,
        }
        # Decimal textual scale is not an economic difference.
        canonical["request"]["investment"] = str(request.investment.normalize())
        return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()

    def _check_request(self, request: OrderRequest) -> None:
        config = self.service._config
        if (
            not config.enable_test_orders
            or config.environment != Environment.TEST
            or request.mode != "OPTION"
            or request.timeframe not in OPTION_DURATION
            or not isinstance(request.investment, Decimal)
            or not request.investment.is_finite()
            or request.investment <= 0
            or request.investment != request.investment.to_integral_value()
            or request.price is not None
        ):
            raise OrderError(
                "Only opted-in TEST OPTION (M1/M5/M15) integer investments "
                "with live prices are supported."
            )

    async def place(self, request: OrderRequest, timing: Timing | None) -> Order:
        self._check_request(request)
        if self._closed:
            raise OrderError("Execution client is closed.")
        if self._journal_failed:
            raise StorageError("Execution requires a new client after journal failure.")
        _, binding = self._storage()
        signal = timing.signal_id if timing is not None else uuid4().hex
        # Repeated signals retain the persisted target even if the minute has advanced.
        previous = self._records.get(signal)
        target = (
            timing.entry_at
            if timing is not None
            else (previous.intended_entry_at if previous else None)
        )
        if target is not None:
            intent = self._intent(request, target.isoformat())
            flight = self._flights.get(signal)
            if flight is not None:
                if flight.intent_hash != intent:
                    raise OrderConflictError("Signal identity already has a different intent.")
                return await asyncio.shield(flight.task)
            if previous is not None:
                if previous.intent_hash != intent:
                    raise OrderConflictError("Signal identity already has a different intent.")
                return await self._existing(previous)
        if len(self._flights) >= self.service._config.max_pending_signals:
            raise OrderError("The bounded signal queue is full.")
        try:
            deadline = self.context.realtime.signal_clock.deadline(
                timing, timeframe=request.timeframe
            )
        except OrderError:
            self._metric("deadlines")
            if timing is not None:
                await self._persist(
                    JournalEntry(
                        signal_id=signal,
                        client_order_id=str(uuid4()),
                        intent_hash=self._intent(request, timing.entry_at.isoformat()),
                        state="NOT_SENT",
                        request=request,
                        intended_entry_at=timing.entry_at,
                        generation=self.context.generation,
                    )
                )
            raise
        intent = self._intent(request, deadline.entry_at.isoformat())
        task = asyncio.create_task(
            self._execute(request, signal, intent, deadline, binding, self._submission_epoch)
        )
        self._flights[signal] = _Flight(intent, task)
        try:
            # The first caller owns cancellation. Duplicate callers only observe its task.
            return await task
        finally:
            self._flights.pop(signal, None)

    async def _persist(self, entry: JournalEntry) -> None:
        store, binding = self._storage()
        try:
            await store.write_journal(binding, entry)
        except StorageError:
            self._fail_journal()
            raise
        self._records[entry.signal_id] = entry
        self._by_client[entry.client_order_id] = entry.signal_id

    async def _finish_cancel(self, entry: JournalEntry, dispatched: bool) -> None:
        async def persist_outcome() -> None:
            async with self._update_lock:
                current = self._records.get(entry.signal_id, entry)
                if current.state in {"ACCEPTED", "TERMINAL"}:
                    return
                updated = current.model_copy(
                    update={"state": "UNKNOWN" if dispatched else "NOT_SENT"}
                )
                await self._persist(updated)

        cleanup = asyncio.create_task(persist_outcome())
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                pass
        cleanup.result()

    async def _ready(self, deadline: EntryDeadline) -> None:
        while not self.context.readiness.orders_ready:
            if self.context.state in {ConnState.AUTH_REQUIRED, ConnState.CLOSED}:
                raise OrderError("Execution requires an authenticated live TEST session.")
            remaining = deadline.remaining(self.context.clock)
            if remaining <= 0:
                raise OrderDeadlineError("The original signal deadline expired during recovery.")
            await asyncio.sleep(min(0.025, remaining))

    async def _execute(
        self,
        request: OrderRequest,
        signal: str,
        intent: str,
        deadline: EntryDeadline,
        expected_binding: StorageBinding,
        submission_epoch: int,
    ) -> Order:
        try:
            async with self.context.account_lock:
                if self._storage()[1] != expected_binding:
                    raise OrderError(
                        "The signal's TEST account changed before execution ownership."
                    )
                self.context.active_attempts += 1
            try:
                return await self._execute_owned(
                    request, signal, intent, deadline, submission_epoch
                )
            finally:
                self.context.active_attempts -= 1
        except StorageError:
            # Includes initial reads and errors while persisting cancellation.
            self._fail_journal()
            raise

    def _fail_journal(self) -> None:
        if not self._journal_failed:
            self._submission_epoch += 1
        self._journal_failed = True
        self.context.reconciliation_ready = False

    def _check_submission(self, epoch: int) -> None:
        if self._journal_failed:
            raise StorageError("Execution requires a new client after journal failure.")
        if epoch != self._submission_epoch:
            raise OrderError("An earlier queued submission requires observation before proceeding.")

    async def _default_wire_asset(self, scope: tuple[int, str, int], account_id: str) -> str:
        if self._wire_asset is not None and self._wire_asset_scope == scope:
            return self._wire_asset
        parameters = await self.context.http.request(
            "GET",
            "/parameters",
            headers={
                **authentication_headers(self.context),
                "accountId": account_id,
            },
        )
        asset = parse_default_asset(parameters)
        if (
            self.context.generation == scope[0]
            and self.context.account is not None
            and self.context.account.id == scope[1]
            and id(self.context.session) == scope[2]
        ):
            self._wire_asset = asset
            self._wire_asset_scope = scope
        return asset

    async def _execute_owned(
        self,
        request: OrderRequest,
        signal: str,
        intent: str,
        deadline: EntryDeadline,
        submission_epoch: int,
    ) -> Order:
        store, binding = self._storage()
        existing = await store.read_journal(binding, signal)
        if existing is not None:
            self._remember(existing)
            if existing.intent_hash != intent:
                raise OrderConflictError("Signal identity already has a different intent.")
            return await self._existing(existing)
        entry = JournalEntry(
            signal_id=signal,
            client_order_id=str(uuid4()),
            intent_hash=intent,
            state="INTENDED",
            request=request,
            intended_entry_at=deadline.entry_at,
            generation=self.context.generation,
        )
        dispatched = False
        admitted = False
        quote: Any = None
        try:
            await self._persist(entry)
            remaining = deadline.remaining(self.context.clock)
            if remaining <= 0:
                raise OrderDeadlineError("The original deadline expired before admission.")
            try:
                async with asyncio.timeout(remaining):
                    await self._submission_lock.acquire()
            except TimeoutError:
                raise OrderDeadlineError(
                    "The original deadline expired in the submit queue."
                ) from None
            admitted = True
            self._check_submission(submission_epoch)
            if deadline.expired(self.context.clock):
                raise OrderDeadlineError("The original deadline expired in the submit queue.")
            await self._ready(deadline)
            generation = self.context.generation
            account, session, transport = (
                self.context.account,
                self.context.session,
                self.context.websocket,
            )
            if account is None or session is None or transport is None:
                raise OrderError("Execution context is incomplete.")
            asset = await self.market.asset(request.symbol)
            mode = asset.modes.get("OPTION")
            if (
                asset.market_status != "OPEN"
                or mode is None
                or mode.status != "ACTIVE"
                or request.timeframe not in mode.timeframes
            ):
                raise OrderError(f"Asset is not currently eligible for OPTION/{request.timeframe}.")
            balance = await self.accounts.balance()
            if balance.account_id != account.id or balance.amount < request.investment:
                raise OrderError("Confirmed TEST balance is insufficient.")
            wire_asset = await self._default_wire_asset(
                (generation, account.id, id(session)), account.id
            )
            quote = self.market.stream(request.symbol, request.timeframe)
            async with asyncio.timeout(
                min(self.service._config.request_timeout, deadline.remaining(self.context.clock))
            ):
                candle = await anext(quote)
            received = self.context.clock.monotonic()
            entry = entry.model_copy(update={"generation": generation})

            def preflight() -> None:
                ctx, supervisor = self.context, self.context.realtime
                self._check_submission(submission_epoch)
                if deadline.expired(ctx.clock):
                    raise OrderDeadlineError("The original dispatch deadline has expired.")
                if (
                    ctx.generation != generation
                    or ctx.account != account
                    or ctx.session is not session
                    or ctx.websocket is not transport
                    or supervisor._transport is not transport
                    or not ctx.readiness.orders_ready
                    or supervisor.event_gap
                    or self._event_error
                ):
                    raise OrderError("Execution context changed before dispatch.")
                if ctx.clock.monotonic() - received > 2:
                    raise OrderDeadlineError("The live execution quote is stale.")
                current_asset = next(
                    (item for item in self.market._cache or () if item.symbol == request.symbol),
                    None,
                )
                current_mode = (
                    current_asset.modes.get("OPTION") if current_asset is not None else None
                )
                if (
                    self.market._cache_scope != self.market._scope()[0]
                    or ctx.clock.monotonic() >= self.market._expires_at
                    or current_asset is None
                    or current_asset.market_status != "OPEN"
                    or current_mode is None
                    or current_mode.status != "ACTIVE"
                    or request.timeframe not in current_mode.timeframes
                ):
                    raise OrderError("Current asset configuration no longer permits execution.")
                now = supervisor.broker_clock.now()
                interval_minutes = OPTION_DURATION[request.timeframe] // 60
                expected_candle = now.replace(
                    minute=(now.minute // interval_minutes) * interval_minutes,
                    second=0,
                    microsecond=0,
                )
                if candle.timestamp != expected_candle:
                    raise OrderError("Execution price is not from the current broker candle.")

            preflight()
            self._metric(
                "deadline_remaining_ms",
                round(deadline.remaining(self.context.clock) * 1000),
                total=False,
            )
            payload = build_option_payload(
                request,
                account_id=account.id,
                client_order_id=entry.client_order_id,
                entry_at=deadline.entry_at,
                price=candle.close,
                asset=wire_asset,
            )
            dispatching = entry.model_copy(update={"state": "DISPATCHING"})
            # Set before awaiting durable I/O: cancellation during a write is conservative.
            dispatched = True
            await self._persist(dispatching)
            if await store.read_journal(binding, signal) != dispatching:
                raise StorageError("Durable DISPATCHING readback did not match.")
            preflight()
            self._dispatched_at[signal] = self.context.clock.monotonic()
            async with asyncio.timeout(
                min(
                    deadline.remaining(self.context.clock),
                    self.service._config.transport_budget,
                )
            ):
                await self.context.realtime.publish_order(
                    json.dumps(payload, allow_nan=False),
                    generation=generation,
                    account_id=account.id,
                    check=preflight,
                )
            self._metric("dispatches")
            if quote is not None:
                try:
                    await quote.aclose()
                except Exception:
                    self._metric("cleanup_failures")
                quote = None
            return await self._await_acceptance(entry)
        except asyncio.CancelledError:
            if dispatched and self._accepted(self._records.get(signal, entry)) is None:
                self._submission_epoch += 1
            await self._finish_cancel(entry, dispatched)
            raise
        except (ScheduleMismatchError, ScheduleUnverifiedError):
            self._submission_epoch += 1
            raise
        except Exception as error:
            if isinstance(error, StorageError):
                self._fail_journal()
            elif dispatched and self._accepted(self._records.get(signal, entry)) is None:
                # Already queued calls become NOT_SENT; a later independent call
                # retains the existing contract for observing old UNKNOWN signals.
                self._submission_epoch += 1
            await self._finish_cancel(entry, dispatched)
            if isinstance(error, OrderDeadlineError):
                self._metric("deadlines")
            self._metric("refused")
            if dispatched:
                known = self._accepted(self._records.get(signal, entry))
                if known is not None:
                    return self._schedule(known, entry)
                self._metric("unknown")
                raise OrderUnknownError(
                    "Order dispatch outcome is unknown; retry forbidden."
                ) from None
            raise
        finally:
            try:
                if quote is not None:
                    try:
                        await quote.aclose()
                    except Exception:
                        pass
            finally:
                if admitted:
                    self._submission_lock.release()

    def _remember(self, entry: JournalEntry) -> None:
        current = self._records.get(entry.signal_id)
        if current is not None:
            if (
                current.client_order_id != entry.client_order_id
                or current.intent_hash != entry.intent_hash
            ):
                raise StorageError("Persisted signal has conflicting attempt identity.")
            if current.state == "TERMINAL" or (
                current.state == "ACCEPTED" and entry.state not in {"ACCEPTED", "TERMINAL"}
            ):
                return
        self._records[entry.signal_id] = entry
        self._by_client[entry.client_order_id] = entry.signal_id

    async def _history(self, entry: JournalEntry) -> Order | None:
        result = await self.service.reconcile(
            client_order_id=entry.client_order_id,
            broker_order_id=entry.broker_order_id,
            symbols=(entry.request.symbol,),
            timeframes=(entry.request.timeframe,),
            max_pages=3,
            page_size=100,
            timeout=self.service._config.request_timeout,
        )
        return result.order

    def _schedule(self, order: Order, entry: JournalEntry) -> Order:
        try:
            return validate_option_schedule(
                order, entry_at=entry.intended_entry_at, timeframe=entry.request.timeframe
            )
        except (ScheduleMismatchError, ScheduleUnverifiedError):
            self.context.reconciliation_ready = False
            raise

    async def _await_acceptance(self, entry: JournalEntry) -> Order:
        waiter = self._waiters.setdefault(entry.signal_id, asyncio.Event())
        try:
            async with asyncio.timeout(self.service._config.request_timeout):
                while True:
                    current = self._records.get(entry.signal_id, entry)
                    accepted = self._accepted(current)
                    if accepted is not None:
                        if (
                            accepted.accepted_entry_at is not None
                            and accepted.accepted_duration is not None
                        ):
                            return self._schedule(accepted, entry)
                        break
                    await waiter.wait()
                    waiter.clear()
        except TimeoutError:
            pass
        historical = await self._history(self._records.get(entry.signal_id, entry))
        final_order = historical or self._accepted(self._records.get(entry.signal_id, entry))
        if final_order is not None:
            return self._schedule(final_order, entry)
        await self._finish_cancel(entry, True)
        raise OrderUnknownError("No authoritative acceptance was found; retry forbidden.")

    async def _existing(self, entry: JournalEntry) -> Order:
        if entry.state in {"INTENDED", "NOT_SENT"}:
            raise OrderError("This signal was not dispatched and will not be replayed.")
        accepted = self._accepted(entry)
        if accepted is None:
            accepted = await self._history(entry)
        if accepted is None:
            raise OrderUnknownError("The existing attempt remains inconclusive; retry forbidden.")
        return self._schedule(accepted, entry)

    async def recover(self) -> bool:
        started = self.context.clock.monotonic()
        if self.context.journal_storage is None or self._journal_failed:
            return False
        store, binding = self._storage()
        entries = await store.list_journal(binding)
        self._event_error = False
        for entry in entries:
            self._remember(entry)
            if entry.state in {"DISPATCHING", "UNKNOWN", "ACCEPTED", "TERMINAL"}:
                try:
                    accepted = await self._history(entry)
                except (TransportError, OrderError):
                    accepted = None
                if accepted is None and entry.state in {"DISPATCHING", "UNKNOWN"}:
                    await self._finish_cancel(entry, True)
                elif accepted is not None:
                    self._metric("reconciled")
        self._metric("recoveries")
        self._metric(
            "recovery_ms", round((self.context.clock.monotonic() - started) * 1000), total=False
        )
        # Inconclusive identities remain blocked; independent signals may proceed.
        return True

    async def _close(self) -> None:
        self._closed = True
        tasks = [flight.task for flight in self._flights.values()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)

    async def close(self) -> None:
        if self._closer is None:
            self._closer = asyncio.create_task(self._close())
        cancelled = False
        while not self._closer.done():
            try:
                await asyncio.shield(self._closer)
            except asyncio.CancelledError:
                cancelled = True
        self._closer.result()
        if cancelled:
            raise asyncio.CancelledError
