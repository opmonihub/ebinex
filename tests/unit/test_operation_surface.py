"""Offline operation discovery preserves scope without exposing account identities."""

import json
from datetime import timedelta
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from test_market_inventory import FakeClock, asset
from test_native_queries import accounts_response

from ebinex_sdk import Account, ClientConfig, EbinexClient, Session, TransportError
from ebinex_sdk.transports.http import HttpxTransport


def client_for_surface(*, obsolete: bool = False) -> EbinexClient:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/users/listAccounts":
            if obsolete:
                client._context.generation += 1
            return httpx.Response(200, json=accounts_response())
        assert request.url.path == "/orders/availableSymbols"
        data = asset("DYNAMICUSDT")
        data["configModes"]["RETRACTION_DURATION"] = {
            "status": "INACTIVE",
            "candleTimeFrames": ["M1", "M5"],
        }
        return httpx.Response(200, json=[data])

    config = ClientConfig(asset_cache_ttl=20)
    client = EbinexClient(
        config=config,
        clock=FakeClock(),
        http=HttpxTransport(config, transport=httpx.MockTransport(respond)),
    )
    client._context.account = Account(id="synthetic-test-account", environment="TEST")
    client._context.session = Session(access_token="synthetic-access-token")
    return client


async def test_surface_exposes_real_for_inspection_and_keeps_execution_test_only() -> None:
    client = client_for_surface()
    try:
        surface = await client.market.operation_surface()
        assert surface.environment == "TEST"
        assert surface.generation == client.readiness.generation
        assert surface.expires_at == surface.observed_at + timedelta(seconds=20)
        assert not surface.orders_ready
        assert surface.sources == ("/users/listAccounts", "/orders/availableSymbols")
        assert [(a.environment, a.execution_selectable, a.selected) for a in surface.accounts] == [
            ("REAL", False, False),
            ("TEST", True, True),
        ]
        assert [a.alias for a in surface.accounts] == ["account-real-1", "account-test-1"]
        assert surface.assets[0].symbol == "DYNAMICUSDT"
        option, retraction = surface.assets[0].modes
        assert option.mode == "OPTION" and option.status == "ACTIVE"
        assert [(f.timeframe, f.execution_supported) for f in option.timeframes] == [
            ("M1", True),
            ("M5", False),
        ]
        assert retraction.status == "INACTIVE"
        assert not any(f.execution_supported or f.query_supported for f in retraction.timeframes)
        encoded = surface.model_dump_json()
        assert "synthetic-" not in encoded
        assert "balance" not in encoded
        assert "token" not in encoded
        assert json.loads(encoded)["provenance"] == "http-response"
        with pytest.raises(ValidationError):
            surface.assets[0].modes[0].timeframes[0].execution_supported = True
    finally:
        await client.disconnect()


async def test_surface_rejects_obsolete_account_response() -> None:
    client = client_for_surface(obsolete=True)
    try:
        with pytest.raises(TransportError):
            await client.market.operation_surface()
    finally:
        await client.disconnect()


async def test_surface_expiry_tracks_remaining_inventory_ttl() -> None:
    client = client_for_surface()
    try:
        before = await client.market.operation_surface()
        clock: Any = client._context.clock
        clock.t += 7
        after = await client.market.operation_surface()
        assert after.expires_at - after.observed_at == timedelta(seconds=13)
        assert before.assets == after.assets
    finally:
        await client.disconnect()
