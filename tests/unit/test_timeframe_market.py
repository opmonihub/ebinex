"""Synthetic M5/M15 contracts; native evidence is recorded separately in docs."""

import asyncio
from datetime import timedelta
from typing import Any

import httpx
import pytest
from test_market_candles import START, client_with, row
from test_market_inventory import asset
from test_market_stream import setup, trade
from test_realtime import spin_until

from ebinex_sdk import ClientConfig, EbinexClient, TransportError
from ebinex_sdk.exceptions import UnsupportedMarketError
from ebinex_sdk.services.market import CandleGapError
from ebinex_sdk.transports.http import HttpxTransport


def configured(*, active: bool = True) -> dict[str, Any]:
    data = asset("CRXUSDT", active=active)
    data["configModes"]["OPTION"]["candleTimeFrames"] = ["M1", "M5", "M15"]
    data["configModes"]["RETRACTION_DURATION"] = {"status": "INACTIVE", "candleTimeFrames": ["M1"]}
    return data


@pytest.mark.parametrize("frame,minutes", [("M5", 5), ("M15", 15)])
async def test_query_uses_native_configuration_and_timeframe_alignment(
    frame: str, minutes: int
) -> None:
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/orders/availableSymbols":
            return httpx.Response(200, json=[configured()])
        assert request.url.params["candleTimeFrame"] == frame
        return httpx.Response(200, json=[row(minutes), row()])

    client = client_with(handler)
    try:
        candles = await client.market.get_candles(
            "CRXUSDT", frame, start=START, end=START + timedelta(minutes=minutes), limit=2
        )
        assert [c.timeframe for c in candles] == [frame, frame]
        assert [c.timestamp for c in candles] == [START, START + timedelta(minutes=minutes)]
        assert paths == ["/orders/availableSymbols", "/dataProvider/aggregatedTrades"]
    finally:
        await client.disconnect()


@pytest.mark.parametrize("frame,minutes", [("M5", 5), ("M15", 15)])
async def test_history_gaps_use_the_requested_interval(frame: str, minutes: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[configured()]
            if request.url.path.endswith("availableSymbols")
            else [row(), row(minutes * 3)],
        )

    client = client_with(handler)
    try:
        with pytest.raises(CandleGapError) as caught:
            await client.market.get_candles(
                "CRXUSDT", frame, start=START, end=START + timedelta(minutes=minutes * 3)
            )
        assert caught.value.gaps == (
            (START + timedelta(minutes=minutes), START + timedelta(minutes=minutes * 2)),
        )
    finally:
        await client.disconnect()


@pytest.mark.parametrize("frame", ["M5", "M15"])
async def test_stream_uses_confirmed_graph_contract_and_rejects_wrong_interval(frame: str) -> None:
    market, supervisor, transport = await setup()
    market._context._http = HttpxTransport(
        ClientConfig(),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[configured()])),
    )
    stream = market.stream_candles("CRXUSDT", frame)
    pending = asyncio.create_task(anext(stream))
    destination = f"/topic/graph:CRXUSDT:{frame}"
    try:
        await spin_until(lambda: destination in transport.subscriptions)
        transport.message(destination, trade(1893456000000))
        candle = await asyncio.wait_for(pending, 1)
        assert candle.timeframe == frame and candle.timestamp == START
        pending = asyncio.create_task(anext(stream))
        transport.message(destination, trade(1893456060000))
        with pytest.raises(TransportError):
            await asyncio.wait_for(pending, 1)
    finally:
        await stream.aclose()
        await supervisor.stop()
        await market._context.close()


@pytest.mark.parametrize("frame", ["H1", "D1"])
async def test_unverified_timeframe_fails_before_any_io(frame: str) -> None:
    client = EbinexClient()
    try:
        with pytest.raises(UnsupportedMarketError):
            await client.market.get_candles(
                "CRXUSDT", frame, start=START, end=START + timedelta(hours=1)
            )
        with pytest.raises(UnsupportedMarketError):
            await anext(client.market.stream_candles("CRXUSDT", frame))
        assert client._context._http is None
    finally:
        await client.disconnect()


async def test_inactive_mode_and_unconfigured_timeframe_fail_explicitly() -> None:
    data = configured(active=False)
    client = client_with(lambda _: httpx.Response(200, json=[data]))
    try:
        with pytest.raises(UnsupportedMarketError):
            await client.market.get_timeframes("CRXUSDT", mode="RETRACTION_DURATION")
        with pytest.raises(UnsupportedMarketError):
            await client.market.get_candles(
                "CRXUSDT", "M5", start=START, end=START + timedelta(minutes=5)
            )
        with pytest.raises(UnsupportedMarketError):
            await anext(client.market.stream_candles("CRXUSDT", "M1", mode="RETRACTION_DURATION"))
    finally:
        await client.disconnect()
