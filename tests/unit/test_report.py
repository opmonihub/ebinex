"""Unit tests for /report/operations*, candlesComposition, and auto-resolved history."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from ebinex_sdk import (
    Account,
    Config,
    Direction,
    EbinexClient,
    OrderError,
    Session,
    TransportError,
)
from ebinex_sdk.exceptions import AuthError
from ebinex_sdk.transports.http import HttpxTransport


def _client(handler: Any) -> EbinexClient:
    config = Config()
    client = EbinexClient(
        config=config, http=HttpxTransport(config, transport=httpx.MockTransport(handler))
    )
    client._context.session = Session(access_token="synthetic-token")
    client._context.account = Account(id="synthetic-test", environment="TEST")
    return client


async def test_report_operations_parses_page_and_preserves_non_negative_result() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "orderId": "ord-1",
                        "candleTimeFrame": "M5",
                        "candleStartTime": "2026-11-28T14:00:00+00:00",
                        "orderDirection": "BULL",
                        "symbol": "BTCUSDX",
                        "investment": 10.0,
                        "refund": 0.0,
                        "accept": 1.0,
                        "result": 8.7,
                        "cop": 95000.12,
                        "ccp": 95100.5,
                        "status": "WIN",
                        "createdAt": "2026-11-28T13:59:50+00:00",
                        "source": None,
                    },
                    {
                        "orderId": "ord-2",
                        "candleTimeFrame": "M15",
                        "candleStartTime": "2026-11-28T14:15:00+00:00",
                        "orderDirection": "BEAR",
                        "symbol": "ETHUSDX",
                        "investment": 5.0,
                        "refund": 0.0,
                        "accept": 1.0,
                        "result": 5.0,
                        "cop": 3200.0,
                        "ccp": None,
                        "status": "OPEN",
                        "createdAt": "2026-11-28T14:14:40+00:00",
                        "source": "MANUAL",
                    },
                ],
                "page": 0,
                "pageSize": 20,
                "numberOfElements": 2,
                "totalElements": 2,
                "totalPages": 1,
            },
        )

    client = _client(handler)
    try:
        page = await client.orders.report(
            date_from=date(2026, 11, 18),
            date_to=date(2026, 11, 28),
            directions=(Direction.CALL, Direction.PUT),
            modes=("OPTION",),
            page_size=20,
        )
        assert page.total_elements == 2
        assert page.total_pages == 1
        assert page.items[0].direction == Direction.CALL
        assert page.items[0].result == Decimal("8.7")
        assert page.items[1].closing_price is None
        assert page.items[1].source == "MANUAL"
        assert "ord-1" not in repr(page.items[0])
        assert seen[0].url.path == "/report/operations"
        assert seen[0].url.params["environment"] == "TEST"
        assert seen[0].url.params["operationDirections"] == "BULL,BEAR"
        assert seen[0].url.params["binaryOrderTypes"] == "OPTION"
    finally:
        await client.disconnect()


async def test_report_filters_statistics_revenue_and_candles_composition() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/report/operationFilters":
            return httpx.Response(
                200,
                json={
                    "operationDirections": [{"label": "Call", "value": "BULL"}],
                    "binaryOrderTypes": [{"label": "Option", "value": "OPTION"}],
                    "statuses": [{"label": "Win", "value": "WIN"}],
                    "pairs": [{"label": "BTC/USDX", "value": "BTCUSDX"}],
                },
            )
        if request.url.path == "/report/operationsStatistics":
            return httpx.Response(
                200,
                json={
                    "operationsCount": 12,
                    "revenue": 25.5,
                    "assertivity": 66.67,
                    "totalDeposits": 100.0,
                    "totalWithdrawals": 0.0,
                },
            )
        if request.url.path == "/report/operationsRevenue":
            return httpx.Response(
                200,
                json={
                    "revenueByDate": [{"time": "2026-11-28", "value": 10.5, "accumulated": 25.5}]
                },
            )
        if request.url.path == "/orders/ord-1/candlesComposition":
            return httpx.Response(
                200,
                json=[
                    {
                        "currentOrderCandle": True,
                        "candle": {
                            "t": 1795874400000,
                            "o": 100.0,
                            "h": 105.0,
                            "l": 99.0,
                            "c": 104.0,
                            "v": 12.5,
                        },
                    }
                ],
            )
        raise AssertionError(f"Unexpected path {request.url.path}")

    client = _client(handler)
    try:
        filters = await client.orders.filters()
        assert filters.symbols[0].value == "BTCUSDX"
        stats = await client.orders.stats(symbols=("BTCUSDX",))
        assert stats.operations_count == 12
        assert stats.revenue == Decimal("25.5")
        rev = await client.orders.revenue(symbols=("BTCUSDX",))
        assert rev[0].accumulated == Decimal("25.5")
        comp = await client.orders.composition("ord-1", before=5, after=5)
        assert len(comp) == 1
        assert comp[0].current_order_candle is True
        assert comp[0].timestamp == datetime.fromtimestamp(1795874400, tz=UTC)
    finally:
        await client.disconnect()


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.orders.report(date_from=date(2026, 11, 29), date_to=date(2026, 11, 28)),
        lambda c: c.orders.report(page=-1),
        lambda c: c.orders.report(page_size=0),
        lambda c: c.orders.report(sort_by="unknown"),
        lambda c: c.orders.report(source="BOT"),
        lambda c: c.orders.composition("../secret"),
        lambda c: c.orders.composition("ord-1", before=-1),
        lambda c: c.orders.stats(statuses=()),
        lambda c: c.orders.revenue(directions=()),
        lambda c: c.orders.stats(date_from=date(2026, 11, 29), date_to=date(2026, 11, 28)),
    ],
)
async def test_invalid_report_parameters_fail_before_http(call: Any) -> None:
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    client = _client(handler)
    try:
        with pytest.raises(OrderError):
            await call(client)
        assert not called
    finally:
        await client.disconnect()


async def test_report_rejects_malformed_payload_and_generation_change() -> None:
    def bad_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": "not-a-list"})

    client = _client(bad_handler)
    try:
        with pytest.raises(TransportError):
            await client.orders.report()
    finally:
        await client.disconnect()

    def gen_handler(_: httpx.Request) -> httpx.Response:
        client2._context.generation += 1
        return httpx.Response(
            200,
            json={
                "operationsCount": 0,
                "revenue": 0,
                "assertivity": 0,
                "totalDeposits": 0,
                "totalWithdrawals": 0,
            },
        )

    client2 = _client(gen_handler)
    try:
        with pytest.raises(TransportError):
            await client2.orders.stats(symbols=("BTCUSDX",))
    finally:
        await client2.disconnect()


async def test_report_statistics_auto_resolves_symbols() -> None:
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
        return httpx.Response(
            200,
            json={
                "operationsCount": 3,
                "revenue": 1.5,
                "assertivity": 50.0,
                "totalDeposits": 0.0,
                "totalWithdrawals": 0.0,
            },
        )

    client = _client(handler)
    try:
        stats = await client.orders.stats()
        assert stats.operations_count == 3
        assert seen[0][0] == "/orders/availableSymbols"
        assert seen[1][0] == "/report/operationsStatistics"
        assert seen[1][1]["symbols"] == "BTCUSDX"
    finally:
        await client.disconnect()


async def test_report_401_clears_session() -> None:
    client = _client(lambda _: httpx.Response(401))
    try:
        with pytest.raises(AuthError):
            await client.orders.report()
        assert client._context.session is None
    finally:
        await client.disconnect()
