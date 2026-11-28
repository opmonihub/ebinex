"""Synthetic candle responses; historical samples are never invented into gaps."""

import asyncio
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from ebinex_sdk import Account, Config, EbinexClient, Environment, Session
from ebinex_sdk.exceptions import AuthError, TransportError
from ebinex_sdk.services import market
from ebinex_sdk.transports.http import HttpxTransport

START = datetime(2030, 1, 1, tzinfo=UTC)
MILLISECOND_START = 1893456000000


def row(offset: int = 0, **changes: Any) -> dict[str, Any]:
    return {
        "t": MILLISECOND_START + offset * 60_000,
        "o": "10.1234567890123456789",
        "h": "12",
        "l": "9",
        "c": "11",
        "v": "0.000000000001",
        "n": None,
        "f": None,
        "u": None,
        "vw": None,
        **changes,
    }


def client_with(handler: Any) -> EbinexClient:
    config = Config()
    client = EbinexClient(
        config=config, http=HttpxTransport(config, transport=httpx.MockTransport(handler))
    )
    client._context.session = Session(access_token=SecretStr("synthetic-token"))
    client._context.account = Account(id="synthetic-test", environment=Environment.TEST)
    return client


async def test_get_candles_sorts_exact_decimals_and_observed_http_contract() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/dataProvider/aggregatedTrades"
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        assert request.headers["accountId"] == "synthetic-test"
        assert dict(request.url.params) == {
            "symbol": "SYNTHETIC",
            "candleTimeFrame": "M1",
            "from": str(MILLISECOND_START),
            "to": str(MILLISECOND_START + 60_000),
            "limit": "2",
        }
        return httpx.Response(200, json=[row(1), row(0)])

    client = client_with(handler)
    try:
        candles = await client.market.candles(
            "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=1), limit=2
        )
        assert [item.timestamp for item in candles] == [START, START + timedelta(minutes=1)]
        assert candles[0].open == Decimal("10.1234567890123456789")
        assert candles[0].volume == Decimal("0.000000000001")
        assert candles[0].symbol == "SYNTHETIC" and candles[0].timeframe == "M1"
        assert client.market._refresh_task is None
    finally:
        await client.disconnect()


async def test_sparse_native_shape_raises_gap_with_actual_rows() -> None:
    client = client_with(lambda request: httpx.Response(200, json=[row(1), row(4)]))
    try:
        with pytest.raises(TransportError) as caught:
            await client.market.candles(
                "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=4), limit=2
            )
        assert isinstance(caught.value, market.CandleGapError)
        assert [item.timestamp for item in caught.value.candles] == [
            START + timedelta(minutes=1),
            START + timedelta(minutes=4),
        ]
        assert caught.value.gaps == ((START + timedelta(minutes=2), START + timedelta(minutes=3)),)
    finally:
        await client.disconnect()


async def test_empty_and_limit_truncated_boundaries_are_not_fabricated() -> None:
    responses = [[], [row(2), row(3)]]
    client = client_with(lambda request: httpx.Response(200, json=responses.pop(0)))
    try:
        assert (
            await client.market.candles(
                "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=10), limit=2
            )
            == ()
        )
        candles = await client.market.candles(
            "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=10), limit=2
        )
        assert len(candles) == 2
    finally:
        await client.disconnect()


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"data": []},
        ["invalid"],
        [row(), row()],
        [row(-1)],
        [row(2)],
        [row(t=True)],
        [row(t=str(MILLISECOND_START))],
        [row(t=MILLISECOND_START + 1)],
        [row(o="NaN")],
        [row(v="Infinity")],
        [row(o=True)],
        [row(h="10")],
        [row(l="11")],
        [row(v="-1")],
        [row(c="0")],
        [row(v=None)],
    ],
)
async def test_invalid_candle_envelopes_are_safe_explicit_errors(response: Any) -> None:
    client = client_with(lambda request: httpx.Response(200, json=response))
    try:
        with pytest.raises(TransportError) as caught:
            await client.market.candles(
                "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=1), limit=2
            )
        assert "synthetic-token" not in str(caught.value)
    finally:
        await client.disconnect()


async def test_over_limit_is_rejected_instead_of_silently_truncated() -> None:
    client = client_with(lambda request: httpx.Response(200, json=[row(), row(1), row(2)]))
    try:
        with pytest.raises(TransportError):
            await client.market.candles(
                "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=2), limit=2
            )
    finally:
        await client.disconnect()


@pytest.mark.parametrize(
    "changes",
    [
        {"timeframe": "H4"},
        {"symbol": ""},
        {"start": START.replace(tzinfo=None)},
        {"end": START},
        {"limit": 0},
        {"limit": 2001},
        {"limit": True},
        {"start": START.replace(microsecond=1)},
    ],
)
async def test_invalid_request_does_not_open_http(changes: dict[str, Any]) -> None:
    values = {
        "symbol": "SYNTHETIC",
        "timeframe": "M1",
        "start": START,
        "end": START + timedelta(minutes=1),
        "limit": 2,
        **changes,
    }
    client = EbinexClient()
    with pytest.raises(TransportError):
        await client.market.candles(**values)
    assert client._context._http is None
    await client.disconnect()


async def test_timezone_conversion_and_missing_authentication() -> None:
    client = EbinexClient()
    with pytest.raises(AuthError):
        await client.market.candles(
            "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=1), limit=2
        )
    assert client._context._http is None
    await client.disconnect()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["from"] == str(MILLISECOND_START)
        return httpx.Response(200, json=[row()])

    client = client_with(handler)
    try:
        await client.market.candles(
            "SYNTHETIC",
            "M1",
            start=START.astimezone(timezone(timedelta(hours=-3))),
            end=START + timedelta(minutes=1),
            limit=2,
        )
    finally:
        await client.disconnect()


async def test_context_switch_rejects_inflight_candles() -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(200, json=[row()])

    client = client_with(handler)
    task = asyncio.create_task(
        client.market.candles(
            "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=1), limit=2
        )
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        client._context.generation += 1
        release.set()
        with pytest.raises(TransportError):
            await task
    finally:
        release.set()
        await client.disconnect()


def test_parser_drops_unknown_fields_and_accepts_exact_wire_numbers() -> None:
    parsed = market._parse_candles(
        [row(o=10, h=12.5, l="9", c=Decimal("11"), private_field="discard")],
        symbol="SYNTHETIC",
        start_ms=MILLISECOND_START,
        end_ms=MILLISECOND_START + 60_000,
        limit=2,
    )
    assert parsed[0].open == Decimal("10")
    assert parsed[0].high == Decimal("12.5")
    assert not hasattr(parsed[0], "private_field")


async def test_revoked_candle_session_removes_readiness() -> None:
    client = client_with(lambda request: httpx.Response(401))
    try:
        with pytest.raises(AuthError):
            await client.market.candles(
                "SYNTHETIC", "M1", start=START, end=START + timedelta(minutes=1), limit=2
            )
        assert client._context.session is None
        assert not client.readiness.authenticated
        assert client._context.generation > 0
    finally:
        await client.disconnect()


async def test_get_candles_optional_start_end_computes_aligned_wire_bounds() -> None:
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=[])

    client = client_with(handler)
    try:
        assert await client.market.candles("SYNTHETIC", "M1", limit=2) == ()
        assert await client.market.candles("SYNTHETIC", "M1", limit=2000) == ()
        assert "from" in seen[0] and "to" in seen[0]
        assert int(seen[0]["from"]) < int(seen[0]["to"])
        assert seen[1]["limit"] == "2000"
    finally:
        await client.disconnect()
