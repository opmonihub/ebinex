"""Synthetic HTTP responses exercise market inventory; no real broker I/O."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from ebinex_sdk._context import ClientContext
from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import AuthenticationError, TransportError
from ebinex_sdk.models import Account, AccountEnvironment, Session
from ebinex_sdk.services import market as market_module
from ebinex_sdk.services.market import MarketService
from ebinex_sdk.transports.http import HttpxTransport


def asset(symbol: str, *, market: str = "OPEN", active: bool = True) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "symbolLabel": symbol,
        "symbolType": "CRYPTO",
        "marketStatus": market,
        "configModes": {
            "OPTION": {
                "status": "ACTIVE" if active else "INACTIVE",
                "candleTimeFrames": ["M1", "M5"],
                "payout": "96.123456789",
                "dojiResult": "LOSS",
                "orderType": "OPTION",
                "displayOrder": 1,
            }
        },
    }


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.now = datetime(2026, 11, 14, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.t

    def utcnow(self) -> datetime:
        return self.now


@pytest.fixture
async def inventory() -> Any:
    state: dict[str, Any] = {
        "body": [
            asset("BTCUSDT", active=False),
            asset("BTCUSDX"),
            asset("NEWUSDT"),
            asset("CLOSEDUSDT", market="CLOSED"),
        ]
    }
    calls: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if callback := state.get("callback"):
            await callback()
        return httpx.Response(200, json=state["body"])

    config = ClientConfig(asset_cache_ttl=10)
    clock = FakeClock()
    transport = HttpxTransport(config, transport=httpx.MockTransport(handle))
    context = ClientContext(config, http=transport, clock=clock)
    context.session = Session(access_token=SecretStr("synthetic-token"))
    context.account = Account(id="synthetic-test", environment=AccountEnvironment.TEST)
    service = MarketService(config, context=context)
    yield service, context, clock, state, calls
    stop = getattr(service, "_stop_refresh", None)
    if stop is not None:
        await stop()
    await context.close()


async def test_dynamic_eligibility_preserves_exact_symbols_and_complete_inventory(
    inventory: Any,
) -> None:
    service, _, _, _, calls = inventory
    eligible = await service.list_assets()
    assert [a.symbol for a in eligible] == ["BTCUSDX", "NEWUSDT"]
    assert [a.symbol for a in await service.list_assets(mode=None)] == [
        "BTCUSDT",
        "BTCUSDX",
        "NEWUSDT",
        "CLOSEDUSDT",
    ]
    assert (await service.get_asset("BTCUSDT")).modes["OPTION"].status == "INACTIVE"
    with pytest.raises(TransportError):
        await service.get_timeframes("BTCUSDT")
    assert await service.get_timeframes("BTCUSDX") == ("M1", "M5")
    assert await service.list_assets(timeframe="M15") == ()
    assert len(calls) == 1
    assert calls[0].url.path == "/orders/availableSymbols"
    assert calls[0].headers["Authorization"] == "Bearer synthetic-token"
    assert calls[0].headers["accountId"] == "synthetic-test"


async def test_inventory_money_and_mappings_are_immutable_and_raw_is_not_copied(
    inventory: Any,
) -> None:
    service, _, _, state, _ = inventory
    state["body"][1]["privateExtension"] = {"token": "synthetic-private-token"}
    current = await service.get_asset("BTCUSDX")
    assert current.modes["OPTION"].payout == Decimal("96.123456789")
    assert current.raw == {}
    assert "synthetic-private-token" not in repr(current.model_dump())
    with pytest.raises(TypeError):
        current.modes["OPTION"] = current.modes["OPTION"]
    assert isinstance(current.model_dump()["modes"], dict)


async def test_cache_is_fresh_until_monotonic_expiry_and_rechecks_eligibility(
    inventory: Any,
) -> None:
    service, _, clock, state, calls = inventory
    assert len(await service.list_assets()) == 2
    state["body"][1]["configModes"]["OPTION"]["status"] = "INACTIVE"
    clock.t = 9.999
    assert len(await service.list_assets()) == 2
    clock.t = 10.0
    assert [a.symbol for a in await service.list_assets()] == ["NEWUSDT"]
    assert len(calls) == 2


async def test_concurrent_cache_misses_share_one_refresh(inventory: Any) -> None:
    service, _, _, _, calls = inventory
    results = await asyncio.gather(*(service.list_assets() for _ in range(8)))
    assert all(len(result) == 2 for result in results)
    assert len(calls) == 1


async def test_context_change_invalidates_fresh_cache(inventory: Any) -> None:
    service, context, _, state, calls = inventory
    await service.list_assets()
    context.generation += 1
    state["body"] = [asset("FUTUREUSDT")]
    assert [a.symbol for a in await service.list_assets()] == ["FUTUREUSDT"]
    assert len(calls) == 2


async def test_inflight_response_from_old_generation_is_rejected(inventory: Any) -> None:
    service, context, _, state, _ = inventory

    async def change_account() -> None:
        context.generation += 1

    state["callback"] = change_account
    with pytest.raises(TransportError):
        await service.list_assets()


@pytest.mark.parametrize(
    "mutation", ["market", "mode_status", "mode_name", "frames", "money", "duplicate"]
)
async def test_unknown_or_malformed_inventory_fails_closed_without_raw_context(
    inventory: Any,
    mutation: str,
) -> None:
    service, _, _, state, _ = inventory
    entry = state["body"][0]
    if mutation == "market":
        entry["marketStatus"] = "synthetic-private-token"
    elif mutation == "mode_status":
        entry["configModes"]["OPTION"]["status"] = "synthetic-private-token"
    elif mutation == "mode_name":
        entry["configModes"]["synthetic-private-token"] = entry["configModes"].pop("OPTION")
    elif mutation == "frames":
        entry["configModes"]["OPTION"]["candleTimeFrames"] = "M1"
    elif mutation == "money":
        entry["configModes"]["OPTION"]["payout"] = "synthetic-private-token"
    else:
        state["body"].append(entry.copy())
    with pytest.raises(TransportError) as caught:
        await service.list_assets()
    assert caught.value.__context__ is None
    assert "synthetic-private-token" not in repr(caught.value)


@pytest.mark.parametrize("missing", ["session", "account", "expired", "real"])
async def test_unauthenticated_or_unconfirmed_context_never_dispatches(
    inventory: Any, missing: str
) -> None:
    service, context, clock, _, calls = inventory
    if missing == "session":
        context.session = None
    elif missing == "account":
        context.account = None
    elif missing == "expired":
        context.session = Session(
            access_token=SecretStr("synthetic"), expires_at=clock.utcnow() - timedelta(seconds=1)
        )
    else:
        context.account = Account(id="synthetic-real", environment=AccountEnvironment.REAL)
    with pytest.raises((AuthenticationError, TransportError)):
        await service.list_assets()
    assert calls == []


async def test_symbol_lookup_is_exact_and_absence_is_explicit(inventory: Any) -> None:
    service, _, _, _, _ = inventory
    for symbol in ("BTC", "btcusdx", " BTCUSDX"):
        with pytest.raises(TransportError):
            await service.get_asset(symbol)


async def test_background_refresh_updates_inventory_and_stops_cleanly(
    inventory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, state, calls = inventory
    tick = asyncio.Event()
    refreshed = asyncio.Event()

    async def fake_sleep(delay: float) -> None:
        await tick.wait()
        tick.clear()

    async def mark_refreshed() -> None:
        refreshed.set()

    monkeypatch.setattr(market_module, "sleep", fake_sleep, raising=False)
    await service.list_assets()
    state["body"] = [asset("DYNAMICUSDT")]
    state["callback"] = mark_refreshed
    tick.set()
    await asyncio.wait_for(refreshed.wait(), timeout=5)
    assert [a.symbol for a in await service.list_assets()] == ["DYNAMICUSDT"]
    await service._stop_refresh()
    assert service._refresh_task is None
    assert len(calls) == 2


async def test_valid_warm_cache_does_not_wait_for_background_network_refresh(
    inventory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, state, _ = inventory
    tick = asyncio.Event()
    entered = asyncio.Event()
    release = asyncio.Event()

    async def fake_sleep(delay: float) -> None:
        await tick.wait()
        tick.clear()

    async def block_refresh() -> None:
        entered.set()
        await release.wait()

    monkeypatch.setattr(market_module, "sleep", fake_sleep, raising=False)
    await service.list_assets()
    state["callback"] = block_refresh
    tick.set()
    await entered.wait()
    try:
        result = await asyncio.wait_for(service.list_assets(), timeout=0.1)
        assert [a.symbol for a in result] == ["BTCUSDX", "NEWUSDT"]
    finally:
        release.set()


async def test_shutdown_does_not_restart_refresh_after_inflight_query_finishes(
    inventory: Any,
) -> None:
    service, _, _, state, _ = inventory
    entered = asyncio.Event()
    release = asyncio.Event()

    async def block_request() -> None:
        entered.set()
        await release.wait()

    state["callback"] = block_request
    pending = asyncio.create_task(service.list_assets())
    await entered.wait()
    await service._stop_refresh()
    release.set()
    assert len(await pending) == 2
    assert service._refresh_task is None
