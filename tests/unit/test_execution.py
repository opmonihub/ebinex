"""Offline public execution scenarios; synthetic broker, real encrypted journal."""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from test_realtime import FakeClock
from test_stream import MarketTransport, trade

from ebinex_sdk import (
    Config,
    Credentials,
    EbinexClient,
    OrderRequest,
    StorageConfig,
    Timing,
)
from ebinex_sdk.config import JournalConfig
from ebinex_sdk.exceptions import (
    OrderConflictError,
    OrderError,
    OrderUnknownError,
    ScheduleMismatchError,
    ScheduleUnverifiedError,
    TransportError,
)
from ebinex_sdk.models import Order
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.protocols.stomp import decode_frames
from ebinex_sdk.services._history import merge_orders, parse_history
from ebinex_sdk.storage import protect_private_path
from ebinex_sdk.transports.http import HttpxTransport


class Broker(MarketTransport):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, Any]] = []
        self.orders_sent = 0
        self.ack = True
        self.fail_send = False
        self.fail_after_accept = False
        self.hide_history = False
        self.omit_schedule = False
        self.shift_schedule = False
        self.inside_send: Callable[[], None] | None = None
        self.send_gate: asyncio.Event | None = None
        self.send_entered = asyncio.Event()

    async def send_checked(self, message: str, check: Callable[[], None]) -> None:
        self.send_entered.set()
        if self.send_gate is not None:
            await self.send_gate.wait()
        check()
        if self.inside_send is not None:
            self.inside_send()
        await self.send(message)

    async def send(self, message: str) -> None:
        await super().send(message)
        for raw in json.loads(message):
            for frame in decode_frames(raw):
                if frame.command == "SUBSCRIBE" and frame.headers["destination"].startswith(
                    "/topic/graph:"
                ):
                    self.message(frame.headers["destination"], trade(1794650400000))
                if (
                    frame.command != "SEND"
                    or frame.headers.get("destination") != "/user/topic/execute"
                ):
                    continue
                self.orders_sent += 1
                if self.fail_send:
                    raise OSError("synthetic-private-send")
                payload = json.loads(frame.body)
                assert "interactionProof" not in payload
                assert payload["asset"] == "USDT"
                assert isinstance(payload["price"], int | float)
                end = datetime.fromtimestamp(payload["candleEndTime"] / 1000, UTC)
                row = {
                    **payload,
                    "id": f"synthetic-broker-{self.orders_sent}",
                    "status": "PENDING",
                    "candleStartTime": (end - timedelta(minutes=1)).isoformat(),
                    "candleEndTime": end.isoformat(),
                    "invest": 1,
                    "environment": "TEST",
                }
                if self.shift_schedule:
                    row["candleStartTime"] = end.isoformat()
                    row["candleEndTime"] = (end + timedelta(minutes=1)).isoformat()
                if self.omit_schedule:
                    row.pop("candleStartTime")
                    row.pop("candleEndTime")
                self.rows.append(row)
                if self.fail_after_accept:
                    raise OSError("synthetic-post-write-loss")
                if self.ack:
                    self.message("/user/topic/execute", row)


async def connected(tmp_path: Path, **options: Any) -> tuple[EbinexClient, Broker, FakeClock]:
    key = tmp_path / "synthetic.storage-key"
    key.write_bytes(bytes(range(32)))
    protect_private_path(key, directory=False)
    settings = Config(
        enable_test_orders=True,
        order_journal=JournalConfig(
            storage=StorageConfig(
                data_directory=tmp_path / "data",
                key_file=key,
            )
        ),
        request_timeout=0.3,
        **options,
    )
    broker, clock = Broker(), FakeClock()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            return httpx.Response(
                200,
                json={
                    "token": "synthetic-token",
                    "user": {"id": "synthetic-user"},
                    "accounts": [
                        {
                            "id": "synthetic-account",
                            "environment": "TEST",
                            "userRole": "REGULAR",
                            "userId": "synthetic-user",
                        }
                    ],
                },
            )
        if request.url.path == "/users/listAccounts":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "synthetic-account",
                        "environment": "TEST",
                        "userRole": "REGULAR",
                        "defaultCoinBalance": 10,
                    }
                ],
            )
        if request.url.path == "/orders/availableSymbols":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": symbol,
                        "marketStatus": "OPEN",
                        "configModes": {
                            "OPTION": {"status": "ACTIVE", "candleTimeFrames": ["M1"]},
                        },
                    }
                    for symbol in ("BTCUSDX", "ETHUSDX")
                ],
            )
        if request.url.path == "/parameters":
            return httpx.Response(200, json=[{"key": "DEFAULT_COIN", "value": "USDT"}])
        if request.url.path == "/orders":
            return httpx.Response(200, json=[] if broker.hide_history else broker.rows)
        raise AssertionError(request.url.path)

    client = EbinexClient(
        Credentials(email="synthetic@example.invalid", password=SecretStr("synthetic-password")),
        settings,
        websocket=broker,
        clock=clock,
        http=HttpxTransport(settings, transport=httpx.MockTransport(handle)),
    )
    await client.connect()
    return client, broker, clock


def request(investment: str = "1") -> OrderRequest:
    return OrderRequest(
        symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal(investment), timeframe="M1"
    )


def timing() -> Timing:
    return Timing(signal_id="synthetic-signal", entry_at=datetime(2026, 11, 14, 10, 1, tzinfo=UTC))


def test_later_authoritative_schedule_and_profit_fill_missing_facts_without_regression() -> None:
    missing = Order(
        id="synthetic-order",
        account_id="synthetic-account",
        status="WIN",
        client_order_id="synthetic-client",
        request=request(),
    )
    complete = missing.model_copy(
        update={
            "accepted_entry_at": timing().entry_at,
            "accepted_duration": 60,
            "profit": Decimal("0.8"),
        }
    )
    merged = merge_orders((missing,), (complete,), (missing,))[0]
    assert merged.accepted_entry_at == timing().entry_at
    assert merged.accepted_duration == 60
    assert merged.profit == Decimal("0.8")


async def test_public_order_path_accepts_pending_and_tracks_terminal(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        assert client.readiness.orders_ready
        order = await client.orders.place(request(), timing=timing())
        assert order.status == "PENDING"
        assert order.intended_entry_at == timing().entry_at
        assert order.accepted_entry_at == timing().entry_at
        broker.rows[0]["status"] = "OPEN"
        broker.message("/user/topic/execute", broker.rows[0])
        broker.rows[0]["status"] = "WIN"
        broker.message("/user/topic/execute", broker.rows[0])
        result = await client.orders.wait(order.id, symbols=("BTCUSDX",), timeout=1)
        assert result.status == "WIN"
        assert (await client.orders.get(order.id, symbols=("BTCUSDX",))).status == "WIN"
        assert broker.orders_sent == 1 and broker.max_readers == 1
        assert "synthetic" not in repr(client.orders.metrics)
    finally:
        await client.disconnect()


async def test_duplicate_and_conflicting_signals_never_send_twice(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        first, duplicate = await asyncio.gather(
            client.orders.place(request(), timing=timing()),
            client.orders.place(request(), timing=timing()),
        )
        assert first.id == duplicate.id
        with pytest.raises(OrderConflictError):
            await client.orders.place(request("2"), timing=timing())
        assert broker.orders_sent == 1
    finally:
        await client.disconnect()


async def test_ambiguous_send_stays_unknown_and_same_signal_cannot_retry(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.fail_send = True
    try:
        for _ in range(2):
            with pytest.raises(OrderUnknownError):
                await client.orders.place(request(), timing=timing())
        store = client._context.journal_storage
        assert store is not None and client._context._auth_binding is not None
        entries = await store.list_journal(client._context._auth_binding)
        assert len(entries) == 1 and entries[0].state == "UNKNOWN"
        assert broker.orders_sent == 1
    finally:
        await client.disconnect()


@pytest.mark.parametrize("changed", ["deadline", "generation", "eligibility"])
async def test_final_check_after_transport_lock_wait_prevents_late_send(
    tmp_path: Path,
    changed: str,
) -> None:
    client, broker, clock = await connected(tmp_path)
    broker.send_gate = asyncio.Event()
    pending = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await asyncio.wait_for(broker.send_entered.wait(), 1)
        if changed == "deadline":
            clock.advance(60)
        elif changed == "generation":
            client._context.generation += 1
        else:
            assert client.market._cache is not None
            client.market._cache = tuple(
                asset.model_copy(update={"market_status": "CLOSED"})
                for asset in client.market._cache
            )
        broker.send_gate.set()
        with pytest.raises(OrderError):
            await pending
        assert broker.orders_sent == 0
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        await client.disconnect()


async def journal(client: EbinexClient) -> tuple[Any, ...]:
    store, binding = client._context.journal_storage, client._context._auth_binding
    assert store is not None and binding is not None
    return await store.list_journal(binding)


async def await_record(client: EbinexClient, state: str) -> None:
    async with asyncio.timeout(2):
        for _ in range(2000):
            rows = await journal(client)
            if rows and rows[0].state == state:
                return
            await asyncio.sleep(0.001)
    raise AssertionError("Expected durable synthetic execution state")


async def test_cancel_before_dispatch_persists_not_sent_without_replay(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    client._context.reconciliation_ready = False
    pending = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await await_record(client, "INTENDED")
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert (await journal(client))[0].state == "NOT_SENT"
        client._context.reconciliation_ready = True
        with pytest.raises(OrderError):
            await client.orders.place(request(), timing=timing())
        assert broker.orders_sent == 0
    finally:
        await client.disconnect()


async def test_cancel_after_dispatch_is_unknown_and_never_repeated(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.ack = False
    broker.hide_history = True
    pending = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await asyncio.wait_for(broker.send_entered.wait(), 2)
        await await_record(client, "DISPATCHING")
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert (await journal(client))[0].state == "UNKNOWN"
        with pytest.raises(OrderUnknownError):
            await client.orders.place(request(), timing=timing())
        assert broker.orders_sent <= 1
    finally:
        await client.disconnect()


async def test_storage_failure_never_invokes_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, broker, _ = await connected(tmp_path)
    store = client._context.journal_storage
    assert store is not None

    async def broken_write(*args: Any) -> None:
        from ebinex_sdk.exceptions import StorageError

        raise StorageError("Protected storage operation failed")

    monkeypatch.setattr(store, "write_journal", broken_write)
    try:
        from ebinex_sdk.exceptions import StorageError

        with pytest.raises(StorageError):
            await client.orders.place(request(), timing=timing())
        assert broker.orders_sent == 0
    finally:
        await client.disconnect()


@pytest.mark.parametrize("missing", [False, True])
async def test_schedule_errors_preserve_the_created_order_and_suspend_readiness(
    tmp_path: Path, missing: bool
) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.omit_schedule = missing
    broker.shift_schedule = not missing
    try:
        with pytest.raises(ScheduleUnverifiedError if missing else ScheduleMismatchError) as caught:
            await client.orders.place(request(), timing=timing())
        assert caught.value.order.id == broker.rows[0]["id"]
        assert caught.value.order.intended_entry_at == timing().entry_at
        assert not client.readiness.orders_ready
        assert (await journal(client))[0].state == "ACCEPTED"
        assert broker.orders_sent == 1
        await client.connect()  # Explicit synchronization clears the global suspension.
        assert client.readiness.orders_ready
    finally:
        await client.disconnect()


async def test_recovery_classifies_unknown_without_republishing(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.fail_after_accept = True
    try:
        with pytest.raises(OrderUnknownError):
            await client.orders.place(request(), timing=timing())
        assert (await journal(client))[0].state == "UNKNOWN"
        assert await client.orders._execution.recover()
        assert (await journal(client))[0].state == "ACCEPTED"
        recovered = await client.orders.place(request(), timing=timing())
        assert recovered.client_order_id == broker.rows[0]["clientOrderId"]
        assert broker.orders_sent == 1
    finally:
        await client.disconnect()


@pytest.mark.parametrize("seconds", [2, 60])
async def test_recovery_keeps_original_target_or_expires_without_send(
    tmp_path: Path, seconds: int
) -> None:
    client, broker, clock = await connected(tmp_path)
    client._context.reconciliation_ready = False
    pending = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await await_record(client, "INTENDED")
        clock.advance(seconds)
        client._context.reconciliation_ready = True
        if seconds == 60:
            with pytest.raises(OrderError):
                await pending
            assert broker.orders_sent == 0
        else:
            result = await pending
            assert result.intended_entry_at == timing().entry_at
            assert broker.orders_sent == 1
    finally:
        await client.disconnect()


async def test_known_fact_conflicts_remain_errors() -> None:
    base = Order(
        id="synthetic-order",
        account_id="synthetic-account",
        status="WIN",
        request=request(),
        profit=Decimal("1"),
        accepted_entry_at=timing().entry_at,
        accepted_duration=60,
    )
    for altered in (
        base.model_copy(update={"profit": Decimal("2")}),
        base.model_copy(update={"accepted_duration": 120}),
        base.model_copy(update={"account_id": "other"}),
    ):
        with pytest.raises(TransportError):
            merge_orders((base,), (altered,))


async def test_queue_capacity_is_bounded_while_waiting_for_recovery(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path, max_pending_signals=1)
    client._context.reconciliation_ready = False
    first = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await await_record(client, "INTENDED")
        second = timing().model_copy(update={"signal_id": "second-synthetic-signal"})
        with pytest.raises(OrderError, match="queue"):
            await client.orders.place(request(), timing=second)
        assert broker.orders_sent == 0
    finally:
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await client.disconnect()


async def test_stale_recovery_anchor_fails_without_send(tmp_path: Path) -> None:
    client, broker, clock = await connected(tmp_path)
    clock.advance(11)
    client._context.reconciliation_ready = False
    try:
        with pytest.raises(OrderError):
            await client.orders.place(request(), timing=timing())
        assert broker.orders_sent == 0
        assert (await journal(client))[0].state == "NOT_SENT"
    finally:
        await client.disconnect()


async def test_quote_cleanup_failure_cannot_hide_correlated_acceptance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, broker, _ = await connected(tmp_path)
    original = client.market.stream

    async def bad_cleanup(symbol: str, timeframe: str) -> Any:
        events = original(symbol, timeframe)
        try:
            yield await anext(events)
        finally:
            await events.aclose()
            raise TransportError("Synthetic quote cleanup failed")

    monkeypatch.setattr(client.market, "stream", bad_cleanup)
    try:
        order = await client.orders.place(request(), timing=timing())
        assert order.id == broker.rows[0]["id"]
        assert order.status == "PENDING"
        assert (await journal(client))[0].state == "ACCEPTED"
        assert broker.orders_sent == 1
    finally:
        await client.disconnect()


async def test_independent_signals_and_assets_share_candle_without_shared_correlation(
    tmp_path: Path,
) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        other = request().model_copy(update={"symbol": "ETHUSDX"})
        second_timing = timing().model_copy(update={"signal_id": "synthetic-eth-signal"})
        first, second = await asyncio.gather(
            client.orders.place(request(), timing=timing()),
            client.orders.place(other, timing=second_timing),
        )
        assert first.id != second.id
        assert first.client_order_id != second.client_order_id
        assert first.intended_entry_at == second.intended_entry_at
        assert broker.orders_sent == 2 and broker.max_readers == 1
    finally:
        await client.disconnect()


async def test_restarted_client_keeps_unknown_blocked_but_allows_independent_signal(
    tmp_path: Path,
) -> None:
    first, broker, _ = await connected(tmp_path)
    broker.fail_send = True
    try:
        with pytest.raises(OrderUnknownError):
            await first.orders.place(request(), timing=timing())
    finally:
        await first.disconnect()
    second, fresh, _ = await connected(tmp_path)
    try:
        assert second.readiness.orders_ready
        with pytest.raises(OrderUnknownError):
            await second.orders.place(request(), timing=timing())
        independent = timing().model_copy(update={"signal_id": "synthetic-independent"})
        accepted = await second.orders.place(request(), timing=independent)
        assert accepted.status == "PENDING"
        assert fresh.orders_sent == 1
        records = await journal(second)
        assert sorted(row.state for row in records) == ["ACCEPTED", "UNKNOWN"]
    finally:
        await second.disconnect()


async def test_duplicate_observer_cancellation_does_not_cancel_owner(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.send_gate = asyncio.Event()
    owner = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await asyncio.wait_for(broker.send_entered.wait(), 2)
        observer = asyncio.create_task(client.orders.place(request(), timing=timing()))
        await asyncio.sleep(0)
        observer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await observer
        broker.send_gate.set()
        assert (await owner).status == "PENDING"
        assert broker.orders_sent == 1
    finally:
        owner.cancel()
        await asyncio.gather(owner, return_exceptions=True)
        await client.disconnect()


async def test_actual_transport_runs_check_only_after_acquiring_its_send_lock() -> None:
    from test_ws import SyntheticConnector, SyntheticHTTP

    from ebinex_sdk.transports.ws import WsTransport

    connector = SyntheticConnector()
    transport = WsTransport(Config(), SyntheticHTTP(), connector=connector)
    await transport.connect(SecretStr("synthetic-token"))
    await transport._send_lock.acquire()
    allowed = True
    checks = 0

    def check() -> None:
        nonlocal checks
        checks += 1
        if not allowed:
            raise OrderError("Synthetic final check rejected")

    pending = asyncio.create_task(transport.send_checked("synthetic-order", check))
    try:
        await asyncio.sleep(0)
        assert checks == 0
        allowed = False
        transport._send_lock.release()
        with pytest.raises(OrderError):
            await pending
        assert checks == 1
        assert not connector.socket.sent
    finally:
        if transport._send_lock.locked():
            transport._send_lock.release()
        await transport.close()


def test_history_preserves_real_order_with_fractional_positive_duration_as_unverified() -> None:
    row = {
        "id": "synthetic-order",
        "accountId": "synthetic-account",
        "clientOrderId": "synthetic-client",
        "status": "PENDING",
        "symbol": "BTCUSDX",
        "direction": "BULL",
        "invest": 1,
        "binaryOrderType": "OPTION",
        "candleTimeFrame": "M1",
        "candleStartTime": "2026-11-14T10:01:00+00:00",
        "candleEndTime": "2026-11-14T10:01:00.500+00:00",
    }
    order = parse_history([row], account_id="synthetic-account")[0]
    assert order.id == "synthetic-order"
    assert order.accepted_entry_at == timing().entry_at
    assert order.accepted_duration is None


async def test_nan_copy_cannot_escape_typed_execution_validation_or_send(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        invalid = request().model_copy(update={"investment": Decimal("NaN")})
        with pytest.raises(OrderError):
            await client.orders.place(invalid, timing=timing())
        assert broker.orders_sent == 0
    finally:
        await client.disconnect()


async def test_terminal_journal_cannot_regress_after_memory_cache_eviction(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        order = await client.orders.place(request(), timing=timing())
        terminal = order.model_copy(update={"status": "WIN", "profit": Decimal("0.8")})
        await client.orders._execution.ingest(terminal)
        client.orders._execution._orders.clear()
        delayed = await client.orders._execution.ingest(order)
        assert delayed.status == "WIN" and delayed.profit == Decimal("0.8")
        assert (await journal(client))[0].state == "TERMINAL"
    finally:
        await client.disconnect()


async def test_recovery_missing_history_cannot_overwrite_concurrent_terminal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.fail_after_accept = True
    try:
        with pytest.raises(OrderUnknownError):
            await client.orders.place(request(), timing=timing())
        entry = (await journal(client))[0]
        terminal = Order(
            id=broker.rows[0]["id"],
            account_id="synthetic-account",
            status="WIN",
            client_order_id=entry.client_order_id,
            request=entry.request,
            accepted_entry_at=entry.intended_entry_at,
            accepted_duration=60,
        )

        async def concurrent_history(*args: Any) -> None:
            await client.orders._execution.ingest(terminal)
            return None

        monkeypatch.setattr(client.orders._execution, "_history", concurrent_history)
        assert await client.orders._execution.recover()
        assert (await journal(client))[0].state == "TERMINAL"
    finally:
        await client.disconnect()


async def test_checked_transport_validates_inside_the_task_that_invokes_socket_send() -> None:
    from test_ws import SyntheticConnector, SyntheticHTTP, SyntheticSocket

    from ebinex_sdk.transports.ws import WsTransport

    owner: asyncio.Task[Any] | None = None

    class Socket(SyntheticSocket):
        async def send(self, message: str) -> None:
            assert asyncio.current_task() is owner
            await super().send(message)

    connector = SyntheticConnector(Socket())
    transport = WsTransport(Config(), SyntheticHTTP(), connector=connector)
    await transport.connect(SecretStr("synthetic-token"))

    def check() -> None:
        nonlocal owner
        owner = asyncio.current_task()

    try:
        await transport.send_checked("synthetic-message", check)
        assert connector.socket.sent == ["synthetic-message"]
    finally:
        await transport.close()


async def test_restart_retains_terminal_snapshot_when_history_is_inconclusive(
    tmp_path: Path,
) -> None:
    first, broker, _ = await connected(tmp_path)
    try:
        pending = await first.orders.place(request(), timing=timing())
        await first.orders._execution.ingest(
            pending.model_copy(update={"status": "WIN", "profit": Decimal("0.8")})
        )
    finally:
        await first.disconnect()
    restored, fresh, _ = await connected(tmp_path)
    try:
        result = await restored.orders.place(request(), timing=timing())
        assert result.status == "WIN" and result.profit == Decimal("0.8")
        assert (await restored.orders.get(result.id)).status == "WIN"
        assert (await restored.orders.wait(result.id, symbols=("BTCUSDX",))).status == "WIN"
        delayed = await restored.orders._execution.ingest(pending)
        assert delayed.status == "WIN"
        assert (await journal(restored))[0].state == "TERMINAL"
        assert fresh.orders_sent == 0
    finally:
        await restored.disconnect()


async def test_journal_refuses_snapshot_with_private_raw_extension(tmp_path: Path) -> None:
    from ebinex_sdk.exceptions import StorageError

    client, broker, _ = await connected(tmp_path)
    try:
        order = await client.orders.place(request(), timing=timing())
        record = (await journal(client))[0]
        unsafe = record.model_copy(
            update={
                "order_snapshot": order.model_copy(update={"raw": {"token": "synthetic-private"}})
            }
        )
        store, binding = client._context.journal_storage, client._context._auth_binding
        assert store is not None and binding is not None
        with pytest.raises(StorageError):
            await store.write_journal(binding, unsafe)
        assert broker.orders_sent == 1
    finally:
        await client.disconnect()


async def test_recover_skips_history_queries_for_terminal_journal_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ebinex_sdk.services._execution import Executor
    from ebinex_sdk.storage import JournalEntry, StorageBinding, Store

    first, _, _ = await connected(tmp_path)
    try:
        storage_cfg = first.config.order_journal.storage
        assert storage_cfg is not None
    finally:
        await first.disconnect()

    binding = StorageBinding(identity="synthetic-user", account_id="synthetic-account")
    store = Store(storage_cfg)
    await store.open()
    try:
        base_entry_at = timing().entry_at
        for idx in range(120):
            signal_id = f"term-{idx}"
            client_order_id = f"cid-term-{idx}"
            req = request()
            intent = Executor._intent(req, base_entry_at.isoformat())
            snapshot = (
                Order(
                    id=f"broker-term-{idx}",
                    account_id="synthetic-account",
                    status="WIN",
                    client_order_id=client_order_id,
                    request=req,
                    intended_entry_at=base_entry_at,
                    accepted_entry_at=base_entry_at,
                    accepted_duration=60,
                    profit=Decimal("0.8"),
                )
                if idx < 115
                else None
            )
            await store.write_journal(
                binding,
                JournalEntry(
                    signal_id=signal_id,
                    client_order_id=client_order_id,
                    intent_hash=intent,
                    state="TERMINAL",
                    request=req,
                    intended_entry_at=base_entry_at,
                    generation=1,
                    broker_order_id=f"broker-term-{idx}",
                    accepted_entry_at=base_entry_at if snapshot is not None else None,
                    accepted_duration=60 if snapshot is not None else None,
                    order_snapshot=snapshot,
                ),
            )
        accepted_req = request()
        await store.write_journal(
            binding,
            JournalEntry(
                signal_id="open-1",
                client_order_id="cid-open-1",
                intent_hash=Executor._intent(accepted_req, base_entry_at.isoformat()),
                state="ACCEPTED",
                request=accepted_req,
                intended_entry_at=base_entry_at,
                generation=1,
                broker_order_id="broker-open-1",
                accepted_entry_at=base_entry_at,
                accepted_duration=60,
            ),
        )
    finally:
        await store.close()

    history_calls: list[tuple[str, str]] = []
    original_history = Executor._history

    async def spy_history(self: Executor, entry: JournalEntry) -> Order | None:
        history_calls.append((entry.signal_id, entry.state))
        return await original_history(self, entry)

    monkeypatch.setattr(Executor, "_history", spy_history)

    client, _, _ = await connected(tmp_path)
    try:
        assert client.readiness.orders_ready
        assert history_calls == [("open-1", "ACCEPTED")]
        assert len(client.orders._execution._records) == 121
        cached = client.orders._execution.cached("broker-term-0")
        assert cached is not None and cached.status == "WIN"
    finally:
        await client.disconnect()
