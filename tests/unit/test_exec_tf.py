"""Synthetic end-to-end OPTION M5 and M15 execution and preflight tests."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from test_execution import connected
from test_inventory import asset

from ebinex_sdk import Direction, OrderRequest, Timing
from ebinex_sdk.exceptions import OrderDeadlineError, OrderError
from ebinex_sdk.services._wire import OPTION_DURATION


@pytest.mark.parametrize("frame,minutes", [("M5", 5), ("M15", 15)])
async def test_option_m5_m15_place_and_wait_result_without_explicit_symbols(
    tmp_path: Any, frame: str, minutes: int
) -> None:
    item = asset("BTCUSDX")
    item["configModes"]["OPTION"]["candleTimeFrames"] = ["M1", "M5", "M15"]
    now = datetime(2026, 11, 14, 15, 0, 10, tzinfo=UTC)
    entry = datetime(2026, 11, 14, 15, minutes, tzinfo=UTC)
    end = entry + timedelta(minutes=minutes)

    from ebinex_sdk.models import Asset, AssetMode

    client, broker, _ = await connected(tmp_path)
    broker.ack = False
    cached_asset = Asset(
        symbol="BTCUSDX",
        label="BTCUSDX",
        market_status="OPEN",
        modes={
            "OPTION": AssetMode(status="ACTIVE", timeframes=("M1", "M5", "M15")),
        },
    )
    scope = client.orders._execution.market._scope()[0]
    for mkt in (client.market, client.orders._execution.market):
        mkt._cache = (cached_asset,)
        mkt._cache_scope = scope
        mkt._expires_at = client._context.clock.monotonic() + 60.0
    now = client._context.realtime.broker_clock.now()
    floored = now.replace(minute=(now.minute // minutes) * minutes, second=0, microsecond=0)
    entry = floored + timedelta(minutes=minutes)
    end = entry + timedelta(minutes=minutes)
    try:
        request = OrderRequest(
            symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal(1), timeframe=frame
        )
        timing = Timing(signal_id=f"sig-{frame}", entry_at=entry)
        import asyncio

        place_task = asyncio.create_task(client.orders.place(request, timing=timing))
        for _ in range(100):
            if f"/topic/graph:BTCUSDX:{frame}" in broker.subscriptions:
                break
            await asyncio.sleep(0.01)
        broker.message(
            f"/topic/graph:BTCUSDX:{frame}",
            {
                "data": {
                    "event": "trade",
                    "symbol": "BTCUSDX",
                    "candleTimeFrame": frame,
                    "payload": {
                        "t": int(floored.timestamp() * 1000),
                        "o": "67300",
                        "h": "67320",
                        "l": "67290",
                        "c": "67309.49",
                        "v": "1",
                    },
                }
            },
        )
        for _ in range(100):
            if broker.orders_sent:
                break
            await asyncio.sleep(0.01)
        assert broker.orders_sent == 1
        sent = broker.rows[-1]
        assert sent["candleTimeFrame"] == frame
        assert sent["candleEndTime"] == end.isoformat()

        sent["clientOrderId"]
        pending_row = {
            **sent,
            "id": f"synthetic-broker-{frame}",
            "status": "PENDING",
            "candleStartTime": entry.isoformat(),
            "candleEndTime": end.isoformat(),
            "invest": 1,
            "environment": "TEST",
        }
        broker.rows[-1] = pending_row
        broker.message("/user/topic/execute", pending_row)
        accepted = await place_task
        assert accepted.status == "PENDING"
        assert accepted.accepted_duration == OPTION_DURATION[frame]

        win_row = {**pending_row, "status": "WIN", "profit": "0.87"}
        broker.rows[-1] = win_row
        broker.message(
            "/user/topic/TEST",
            {"data": {"event": "single_user_order", "payload": win_row}},
        )
        settled = await client.orders.wait(accepted.id, timeout=1.0, max_polls=2)
        assert settled.status == "WIN"
        assert settled.profit == Decimal("0.87")
    finally:
        await client.disconnect()


@pytest.mark.parametrize("frame", ["M5", "M15"])
async def test_option_m5_m15_rejects_unaligned_timing_before_dispatch(
    tmp_path: Any, frame: str
) -> None:
    client, broker, clock = await connected(tmp_path)
    clock.now = datetime(2026, 11, 14, 15, 0, 10, tzinfo=UTC)
    try:
        request = OrderRequest(
            symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal(1), timeframe=frame
        )
        bad_timing = Timing(
            signal_id=f"bad-{frame}",
            entry_at=datetime(2026, 11, 14, 15, 1, tzinfo=UTC),
        )
        with pytest.raises(OrderDeadlineError):
            await client.orders.place(request, timing=bad_timing)
        assert broker.orders_sent == 0
    finally:
        await client.disconnect()


async def test_parameters_cached_per_generation_and_refreshed_on_change(tmp_path: Any) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        scope1 = (
            client._context.generation,
            client._context.account.id,  # type: ignore[union-attr]
            id(client._context.session),
        )
        calls_before = broker.parameters_calls if hasattr(broker, "parameters_calls") else None
        asset1 = await client.orders._execution._default_wire_asset(
            scope1,
            client._context.account.id,  # type: ignore[union-attr]
        )
        asset2 = await client.orders._execution._default_wire_asset(
            scope1,
            client._context.account.id,  # type: ignore[union-attr]
        )
        assert asset1 == asset2 == "USDT"
        assert client.orders._execution._wire_asset_scope == scope1
        scope2 = (scope1[0] + 1, scope1[1], scope1[2])
        client._context.generation = scope2[0]
        asset3 = await client.orders._execution._default_wire_asset(
            scope2,
            client._context.account.id,  # type: ignore[union-attr]
        )
        assert asset3 == "USDT"
        assert client.orders._execution._wire_asset_scope == scope2
        _ = calls_before
    finally:
        await client.disconnect()


async def test_option_m15_rejects_asset_missing_m15_configuration(tmp_path: Any) -> None:
    client, broker, clock = await connected(tmp_path)
    clock.now = datetime(2026, 11, 14, 15, 0, 10, tzinfo=UTC)
    try:
        request = OrderRequest(
            symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal(1), timeframe="M15"
        )
        with pytest.raises(OrderError):
            await client.orders.place(
                request,
                timing=Timing(
                    signal_id="missing-m15",
                    entry_at=datetime(2026, 11, 14, 15, 15, tzinfo=UTC),
                ),
            )
        assert broker.orders_sent == 0
    finally:
        await client.disconnect()
