"""Synthetic order documents; no broker requests or order publication."""

import asyncio
import importlib
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from ebinex_sdk import Account, Config, EbinexClient, Session
from ebinex_sdk.exceptions import (
    AuthError,
    OrderError,
    TransportError,
)
from ebinex_sdk.models import OrderRequest
from ebinex_sdk.services import _history
from ebinex_sdk.transports.http import HttpxTransport


def document(
    order_id: str = "synthetic-order",
    *,
    client_id: str | None = "synthetic-client",
    status: str = "WIN",
    account_id: str | None = "synthetic-test",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": order_id,
        "symbol": "BTCUSDX",
        "direction": "BULL",
        "invest": "1.123456789",
        "candleTimeFrame": "M1",
        "binaryOrderType": "OPTION",
        "status": status,
        "profit": "0.96123456789",
        "createdAtBrokerTime": "2026-11-14T00:00:50.123Z",
        "candleStartTime": "2026-11-14T00:01:00Z",
        "candleEndTime": "2026-11-14T00:02:00Z",
        "email": "synthetic-private@example.invalid",
        "ip": "192.0.2.1",
    }
    if account_id is not None:
        row["accountId"] = account_id
    if client_id is not None:
        row["clientOrderId"] = client_id
    return row


def parser() -> Any:
    implementation = getattr(_history, "parse_history", None)
    assert implementation is not None, "History parser is not implemented"
    return implementation


def classify(orders: Any, **kwargs: Any) -> Any:
    implementation = getattr(_history, "classify_reconciliation", None)
    assert implementation is not None, "Reconciliation classifier is not implemented"
    return implementation(orders, account_id="synthetic-test", **kwargs)


def test_history_projection_preserves_decimal_schedule_and_drops_private_extensions() -> None:
    (order,) = parser()([document()], account_id="synthetic-test")
    assert order.request.investment == Decimal("1.123456789")
    assert order.profit == Decimal("0.96123456789")
    assert order.request.direction.value == "CALL"
    assert order.accepted_entry_at == datetime(2026, 11, 14, 0, 1, tzinfo=UTC)
    assert order.accepted_duration == 60
    assert order.broker_created_at == datetime(2026, 11, 14, 0, 0, 50, 123000, tzinfo=UTC)
    assert order.raw == {}
    for private in (
        "synthetic-order",
        "synthetic-test",
        "synthetic-client",
        "synthetic-private",
        "192.0.2.1",
    ):
        assert private not in repr(order)
    assert "synthetic-private" not in repr(order.model_dump())


@pytest.mark.parametrize(
    "field,value",
    [
        ("accountId", "different-account"),
        ("status", "UNKNOWN"),
        ("direction", "UP"),
        ("invest", True),
        ("profit", "NaN"),
        ("candleStartTime", "2026-11-14T00:01:00"),
        ("candleEndTime", "2026-11-14T00:00:00Z"),
    ],
)
def test_unsupported_history_never_exposes_validation_input(field: str, value: Any) -> None:
    row = document()
    row[field] = value
    with pytest.raises(TransportError) as caught:
        parser()([row], account_id="synthetic-test")
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert "synthetic" not in str(caught.value)


def test_absent_schedule_remains_unverified_without_reconstruction() -> None:
    row = document()
    del row["candleStartTime"]
    del row["candleEndTime"]
    (order,) = parser()([row], account_id="synthetic-test")
    assert order.accepted_entry_at is None
    assert order.accepted_duration is None


def test_exact_ids_confirm_lost_events_and_legacy_broker_lookup() -> None:
    orders = parser()([document(), document("legacy", client_id=None)], account_id="synthetic-test")
    result = classify(orders, client_order_id="synthetic-client")
    assert result.status.value == "CONFIRMED"
    assert result.order.id == "synthetic-order"
    assert classify(orders, broker_order_id="legacy").status.value == "CONFIRMED"


def test_absence_and_legacy_without_client_id_remain_inconclusive() -> None:
    orders = parser()([document("legacy", client_id=None)], account_id="synthetic-test")
    for candidates in (orders, ()):
        result = classify(candidates, client_order_id="synthetic-client")
        assert result.status.value == "INCONCLUSIVE"
        assert result.order is None
        assert result.reason == "no_authoritative_match"


def test_conflicting_exact_ids_do_not_silently_select_one_order() -> None:
    orders = parser()([document("one"), document("two")], account_id="synthetic-test")
    assert classify(orders, client_order_id="synthetic-client").status.value == "INCONCLUSIVE"
    assert (
        classify(orders, broker_order_id="one", client_order_id="another").status.value
        == "INCONCLUSIVE"
    )


def test_duplicate_pages_merge_exact_ids_and_keep_terminal_outcome() -> None:
    merge = getattr(_history, "merge_orders", None)
    assert merge is not None, "History deduplication is not implemented"
    opened = parser()([document(status="OPEN")], account_id="synthetic-test")
    terminal = parser()([document()], account_id="synthetic-test")
    assert merge(opened, terminal, terminal) == terminal
    assert merge(terminal, opened) == terminal
    contradictory = parser()([document(status="LOSE")], account_id="synthetic-test")
    with pytest.raises(TransportError):
        merge(terminal, contradictory)


@pytest.fixture
async def history_client() -> Any:
    state: dict[str, Any] = {
        "pages": [
            [document("one"), document("two", client_id="second")],
            [document("two", client_id="second"), document("three", client_id=None)],
            [],
        ]
    }
    calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if callback := state.get("callback"):
            await callback()
        page = int(request.url.params["page"])
        return httpx.Response(200, json=state["pages"][min(page, len(state["pages"]) - 1)])

    config = Config()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    client._context.session = Session(access_token="synthetic-token")
    client._context.account = Account(id="synthetic-test", environment="TEST")
    yield client, state, calls
    await client.disconnect()


async def test_history_is_explicit_bounded_paginated_and_deduplicated(history_client: Any) -> None:
    client, _, calls = history_client
    orders = await client.orders.history(symbols=("BTCUSDX",), page_size=2, max_pages=3)
    assert [o.id for o in orders] == ["one", "two", "three"]
    assert len(calls) == 3
    assert all(r.method == "GET" and r.url.path == "/orders" for r in calls)
    assert dict(calls[0].url.params) == {
        "symbols": "BTCUSDX",
        "candleTimeFrames": "M1,M5,M15",
        "statuses": "PENDING,OPEN,CANCELED,REFUNDED,WIN,LOSE",
        "page": "0",
        "size": "2",
    }
    assert calls[0].headers["Authorization"] == "Bearer synthetic-token"
    assert calls[0].headers["accountId"] == "synthetic-test"


async def test_repeated_page_stops_without_false_completeness(history_client: Any) -> None:
    client, state, calls = history_client
    state["pages"] = [[document("one"), document("two", client_id="second")]]
    result = await client.orders.reconcile(
        client_order_id="missing", symbols=("BTCUSDX",), page_size=2
    )
    assert result.status.value == "INCONCLUSIVE"
    assert not result.complete
    assert len(calls) == 2


async def test_get_uses_exact_broker_id_without_invented_endpoint(history_client: Any) -> None:
    client, _, calls = history_client
    order = await client.orders.get("three", symbols=("BTCUSDX",), page_size=2)
    assert order.id == "three"
    assert all(r.url.path == "/orders" for r in calls)


async def test_missing_match_raises_unknown_and_never_authorizes_resubmission(
    history_client: Any,
) -> None:
    client, state, _ = history_client
    state["pages"] = [[]]
    error = importlib.import_module("ebinex_sdk.models.reconcile").InconclusiveError
    with pytest.raises(error) as caught:
        await client.orders.get("missing", symbols=("BTCUSDX",))
    assert caught.value.result.status.value == "INCONCLUSIVE"
    assert caught.value.result.order is None


async def test_history_rejects_account_generation_changes(history_client: Any) -> None:
    client, state, _ = history_client

    async def change_generation() -> None:
        client._context.generation += 1

    state["callback"] = change_generation
    with pytest.raises(TransportError):
        await client.orders.history(symbols=("BTCUSDX",))


async def test_wait_result_polls_until_authoritative_terminal_only(
    history_client: Any, monkeypatch: Any
) -> None:
    client, state, calls = history_client
    state["pages"] = [[document(status="OPEN")]]

    async def settle(delay: float) -> None:
        state["pages"] = [[document(status="LOSE")]]

    from ebinex_sdk.services import orders as orders_module

    monkeypatch.setattr(orders_module, "sleep", settle, raising=False)
    order = await client.orders.wait("synthetic-order", symbols=("BTCUSDX",), max_polls=2)
    assert order.status == "LOSE"
    assert len(calls) == 2


async def test_wait_result_budget_exhaustion_is_inconclusive(
    history_client: Any, monkeypatch: Any
) -> None:
    client, state, calls = history_client
    state["pages"] = [[document(status="OPEN")]]

    async def no_delay(delay: float) -> None:
        pass

    from ebinex_sdk.services import orders as orders_module

    monkeypatch.setattr(orders_module, "sleep", no_delay, raising=False)
    error = importlib.import_module("ebinex_sdk.models.reconcile").InconclusiveError
    with pytest.raises(error) as caught:
        await client.orders.wait("synthetic-order", symbols=("BTCUSDX",), max_polls=2)
    assert caught.value.result.status.value == "INCONCLUSIVE"
    assert caught.value.result.order.status == "OPEN"
    assert len(calls) == 2


async def test_unfiltered_history_or_unauthenticated_context_never_dispatches(
    history_client: Any,
) -> None:
    client, _, calls = history_client
    with pytest.raises(OrderError):
        await client.orders.history(symbols=())
    client._context.session = None
    with pytest.raises(AuthError):
        await client.orders.history()
    assert calls == []


async def test_order_publication_without_opt_in_fails_before_network(history_client: Any) -> None:
    client, _, calls = history_client
    with pytest.raises(OrderError):
        await client.orders.place(
            OrderRequest(symbol="BTCUSDX", direction="CALL", investment=1, timeframe="M1")
        )
    assert calls == []


@pytest.mark.parametrize("status", ["CANCELED", "REFUNDED"])
def test_canceled_or_refunded_is_existing_order_evidence_without_rejection_inference(
    status: str,
) -> None:
    orders = parser()([document(status=status)], account_id="synthetic-test")
    assert classify(orders, client_order_id="synthetic-client").status.value == "CONFIRMED"


@pytest.mark.parametrize(
    "options",
    [
        {"symbols": ()},
        {"symbols": ("BTCUSDX,ETHUSDX",)},
        {"symbols": ("BTCUSDX",), "max_pages": 0},
        {"symbols": ("BTCUSDX",), "timeout": float("nan")},
        {"symbols": ("BTCUSDX",), "statuses": ("UNKNOWN",)},
        {"symbols": ("BTCUSDX",), "timeframes": ("M1,M5",)},
    ],
)
async def test_invalid_search_bounds_and_filters_fail_before_io(
    history_client: Any, options: dict[str, Any]
) -> None:
    client, _, calls = history_client
    with pytest.raises(OrderError):
        await client.orders.history(**options)
    assert calls == []


async def test_page_budget_does_not_become_proof_of_absence(history_client: Any) -> None:
    client, _, calls = history_client
    result = await client.orders.reconcile(
        client_order_id="missing", symbols=("BTCUSDX",), page_size=2, max_pages=1
    )
    assert result.status.value == "INCONCLUSIVE"
    assert not result.complete
    assert result.pages_examined == 1
    assert len(calls) == 1


async def test_time_budget_returns_inconclusive_without_exception_context(
    history_client: Any,
) -> None:
    client, state, calls = history_client

    async def block_response() -> None:
        await asyncio.Event().wait()

    state["callback"] = block_response
    result = await client.orders.reconcile(
        client_order_id="missing", symbols=("BTCUSDX",), timeout=0.01
    )
    assert result.status.value == "INCONCLUSIVE"
    assert not result.complete
    assert len(calls) == 1


async def test_cancellation_during_search_propagates_without_polling_again(
    history_client: Any,
) -> None:
    client, state, calls = history_client
    entered = asyncio.Event()

    async def block_response() -> None:
        entered.set()
        await asyncio.Event().wait()

    state["callback"] = block_response
    pending = asyncio.create_task(client.orders.wait("one", symbols=("BTCUSDX",)))
    await entered.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert len(calls) == 1


async def test_foreign_account_and_server_filter_drift_are_rejected(history_client: Any) -> None:
    client, state, _ = history_client
    state["pages"] = [[document(account_id="other-test")]]
    with pytest.raises(TransportError):
        await client.orders.history(symbols=("BTCUSDX",))
    state["pages"] = [[document()]]
    with pytest.raises(TransportError):
        await client.orders.history(symbols=("BTCUSDT",))


async def test_reconciliation_scopes_legacy_entries_without_claiming_a_client_match(
    history_client: Any,
) -> None:
    client, state, _ = history_client
    state["pages"] = [[document(client_id=None)]]
    result = await client.orders.reconcile(client_order_id="synthetic-client", symbols=("BTCUSDX",))
    assert result.status.value == "INCONCLUSIVE"
    result = await client.orders.reconcile(broker_order_id="synthetic-order", symbols=("BTCUSDX",))
    assert result.status.value == "CONFIRMED"


@pytest.mark.parametrize("surface", ["inventory", "history"])
@pytest.mark.parametrize("stale", [False, True])
async def test_revoked_query_clears_only_its_session_and_preserves_protected_journal(
    tmp_path: Any,
    surface: str,
    stale: bool,
) -> None:
    from ebinex_sdk.config import AuthConfig, JournalConfig, StorageConfig
    from ebinex_sdk.models.readiness import ConnState
    from ebinex_sdk.storage import JournalEntry, StorageBinding, protect_private_path

    key = tmp_path / "external.key"
    key.write_bytes(bytes(range(32)))
    protect_private_path(key, directory=False)
    settings = StorageConfig(data_directory=tmp_path / "data", key_file=key)
    config = Config(
        auth_persistence=AuthConfig(enabled=True, storage=settings),
        order_journal=JournalConfig(storage=settings),
    )
    binding = StorageBinding(identity="synthetic-principal", account_id="synthetic-test")
    old = Session(access_token="old-synthetic-token")
    replacement = Session(access_token="replacement-synthetic-token")
    journal_entry = JournalEntry(
        signal_id="synthetic-signal",
        client_order_id="synthetic-client",
        intent_hash="a" * 64,
        state="UNKNOWN",
        generation=1,
        request=OrderRequest(symbol="BTCUSDX", direction="CALL", investment=1, timeframe="M1"),
        intended_entry_at=datetime(2026, 11, 14, 0, 1, tzinfo=UTC),
    )

    async def revoke(request: httpx.Request) -> httpx.Response:
        if stale:
            client._context.generation += 1
            client._context.session = replacement
            await client._context.save_auth(binding, replacement)
        return httpx.Response(401)

    client = EbinexClient(
        config=config, http=HttpxTransport(config, transport=httpx.MockTransport(revoke))
    )
    context = client._context
    await context.prepare_stores()
    assert context.auth_storage is not None and context.journal_storage is not None
    await context.save_auth(binding, old)
    await context.journal_storage.write_journal(binding, journal_entry)
    context.session = old
    context.principal_id = binding.identity
    context.account = Account(id=binding.account_id, environment="TEST")
    context.state = ConnState.READY
    context.stomp_connected = True
    generation = context.generation
    try:
        with pytest.raises(AuthError):
            if surface == "inventory":
                await client.market.assets()
            else:
                await client.orders.history(symbols=("BTCUSDX",))
        stored = await context.auth_storage.read_stored_session()
        if stale:
            assert context.session is replacement
            assert stored is not None
            assert stored.session == replacement
        else:
            assert context.session is None
            assert stored is None
            assert context.state == ConnState.AUTH_REQUIRED
            assert context.generation > generation
            assert not client.connected
        assert (
            await context.journal_storage.read_journal(binding, journal_entry.signal_id)
            == journal_entry
        )
    finally:
        await client.disconnect()


async def test_history_auto_resolves_symbols_from_inventory_when_omitted() -> None:
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/orders/availableSymbols":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "BTCUSDX",
                        "marketStatus": "OPEN",
                        "configModes": {"OPTION": {"status": "ACTIVE", "candleTimeFrames": ["M1"]}},
                    }
                ],
            )
        return httpx.Response(200, json=[document()])

    config = Config()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    client._context.session = Session(access_token="synthetic-token")
    client._context.account = Account(id="synthetic-test", environment="TEST")
    try:
        orders = await client.orders.history()
        assert len(orders) == 1
        assert seen[0][0] == "/orders/availableSymbols"
        assert seen[1][0] == "/orders"
        assert seen[1][1]["symbols"] == "BTCUSDX"
        assert seen[1][1]["candleTimeFrames"] == "M1,M5,M15"
    finally:
        await client.disconnect()
