"""Exercise all 50 public place calls with synthetic HTTP/WS and a real encrypted journal.

The fake broker settles immediately and keeps time fixed. Native timing/settlement
is deliberately not inferred from this test.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from test_market_stream import trade
from test_order_execution import Broker
from test_realtime import FakeClock

from ebinex_sdk import ClientConfig, Credentials, EbinexClient, OrderJournalConfig
from ebinex_sdk.config import ProtectedStorageConfig
from ebinex_sdk.storage import protect_private_path
from ebinex_sdk.transports.http import HttpxTransport
from tools._m1_load_log import LoadOutput
from tools.native_m1_load_probe import LoadProbe


@pytest.mark.asyncio
async def test_fifty_public_sdk_orders_with_synthetic_broker(tmp_path: Path) -> None:
    key = tmp_path / "key"
    key.write_bytes(bytes(range(32)))
    protect_private_path(key, directory=False)
    storage = ProtectedStorageConfig(data_directory=tmp_path / "data", key_file=key)
    config = ClientConfig(
        enable_test_orders=True, order_journal=OrderJournalConfig(storage=storage)
    )
    broker = Broker()
    original_send = broker.send

    async def send(message: str) -> None:
        before = broker.orders_sent
        await original_send(message)
        if broker.orders_sent != before:
            row = broker.rows[-1]
            row["status"] = "LOSE"
            broker.message("/user/topic/execute", row)

    broker.send = send

    def handle(request: httpx.Request) -> httpx.Response:
        account = {
            "id": "synthetic-account",
            "environment": "TEST",
            "userRole": "REGULAR",
            "userId": "synthetic-user",
            "defaultCoinBalance": 100,
        }
        match request.url.path:
            case "/auth/login":
                return httpx.Response(
                    200,
                    json={
                        "token": "synthetic-token",
                        "user": {"id": "synthetic-user"},
                        "accounts": [account],
                    },
                )
            case "/users/listAccounts":
                return httpx.Response(200, json=[account])
            case "/orders/availableSymbols":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "symbol": symbol,
                            "marketStatus": "OPEN",
                            "configModes": {
                                "OPTION": {"status": "ACTIVE", "candleTimeFrames": ["M1"]}
                            },
                        }
                        for symbol in ("BTCUSDX", "ETHUSDX")
                    ],
                )
            case "/parameters":
                return httpx.Response(200, json=[{"key": "DEFAULT_COIN", "value": "USDT"}])
            case "/orders":
                symbols = request.url.params["symbols"].split(",")
                return httpx.Response(
                    200, json=[row for row in broker.rows if row["symbol"] in symbols]
                )
            case _:
                raise AssertionError("Unexpected synthetic endpoint")

    client = EbinexClient(
        Credentials(email="synthetic@example.invalid", password=SecretStr("synthetic-password")),
        config,
        websocket=broker,
        clock=FakeClock(),
        http=HttpxTransport(config, transport=httpx.MockTransport(handle)),
    )
    writer = LoadOutput(tmp_path / "report.json", tmp_path / "events.jsonl", tmp_path / "data", key)
    await writer.open()
    feeder = None
    probe = None
    try:
        await client.connect()

        async def feed_quotes() -> None:
            sequence = 0
            while True:
                sequence += 1
                for destination in tuple(broker.subscriptions):
                    if destination.startswith("/topic/graph:"):
                        broker.message(destination, trade(1794650400000, v=str(sequence)))
                await asyncio.sleep(0.01)

        feeder = asyncio.create_task(feed_quotes())
        probe = LoadProbe(client, writer, "synthetic-public-sdk")
        probe.report["evidence"] = "synthetic"

        async def target() -> datetime:
            return datetime(2026, 11, 14, 10, 1, tzinfo=UTC)

        probe.prepare_target = target
        await probe.run()
        assert broker.orders_sent == 50, probe.report["errors"]
        assert probe.report["passed"] is True, [row["errors"] for row in probe.rows]
        assert probe.report["counts"]["confirmed"] == 50
        assert client.orders.diagnostics.dispatches == 50
        assert client.orders.diagnostics.settlements == 50
        assert probe.report["execution_events"]["total"] >= 50
        assert probe.report["execution_events"]["overflow"] == 0
        encoded = json.dumps(probe.report) + (tmp_path / "events.jsonl").read_text()
        for private in (
            "synthetic-password",
            "synthetic-token",
            "synthetic-account",
            "synthetic-broker-",
            "clientOrderID",
            "m1-load-",
        ):
            assert private not in encoded
    finally:
        if feeder is not None:
            feeder.cancel()
            await asyncio.gather(feeder, return_exceptions=True)
        await client.disconnect()
        if probe is not None:
            await probe.finish_observer()
        await writer.close()
