"""Synthetic offline integration of the public query lifecycle."""

import asyncio

import pytest
from test_realtime import FakeClock, FakeTransport, spin_until

from ebinex_sdk import Account, AccountEnvironment, EbinexClient, Session


async def authenticated_client(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[EbinexClient, FakeTransport]:
    transport = FakeTransport()
    client = EbinexClient(websocket=transport, clock=FakeClock())

    async def authenticate(credentials: object) -> Session:
        client._context.session = Session(access_token="synthetic-token")
        client._context.account = Account(
            id="synthetic-account", environment=AccountEnvironment.TEST
        )
        return client._context.session

    async def inventory() -> tuple[object, ...]:
        return ()

    monkeypatch.setattr(client.auth, "authenticate", authenticate)
    monkeypatch.setattr(client.market, "list_assets", inventory)
    return client, transport


async def test_connect_synchronizes_queries_and_repeated_connect_has_one_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, transport = await authenticated_client(monkeypatch)
    try:
        await client.connect()
        await client.connect()
        assert client.is_connected
        assert client.readiness.clock_ready
        assert not client.readiness.orders_ready
        assert "proof_unavailable" in client.readiness.reasons
        assert transport.max_readers == 1
    finally:
        await client.disconnect()
    assert not client.is_connected
    assert transport.closed
    assert transport.readers == 0


async def test_readiness_expires_clock_without_waiting_for_monitor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = await authenticated_client(monkeypatch)
    try:
        await client.connect()
        assert client.readiness.clock_ready
        client._context.clock.advance(client.config.clock_sample_ttl + 1)
        assert not client.readiness.clock_ready
    finally:
        await client.disconnect()


async def test_cancel_during_connect_closes_owned_supervisor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, transport = await authenticated_client(monkeypatch)
    transport.answer_ready = False
    pending = asyncio.create_task(client.connect())
    for _ in range(100):
        if transport.frames:
            break
        await asyncio.sleep(0)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert transport.closed
    assert transport.readers == 0
    assert not client.is_connected
    await client.disconnect()


async def test_factory_supplies_fresh_transport_after_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, first = await authenticated_client(monkeypatch)
    second = FakeTransport()
    supplied = iter((first, second))
    client._context.websocket = None
    client._context.websocket_factory = lambda: next(supplied)
    try:
        await client.connect()
        generation = client.readiness.generation
        first.incoming.put_nowait(OSError("synthetic"))
        for _ in range(100):
            if client.readiness.generation > generation:
                break
            await asyncio.sleep(0.01)
        await spin_until(lambda: client.is_connected)
        assert first.closed
        assert second.max_readers == 1
    finally:
        await client.disconnect()
    assert second.closed


async def test_supervisor_stop_failure_still_closes_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = await authenticated_client(monkeypatch)
    supervisor = client._context.realtime
    closed = False

    async def failed_stop() -> None:
        raise RuntimeError("synthetic-cleanup")

    async def close_http() -> None:
        nonlocal closed
        closed = True

    monkeypatch.setattr(supervisor, "stop", failed_stop)
    monkeypatch.setattr(client._context.http, "close", close_http)
    with pytest.raises(RuntimeError, match="synthetic-cleanup"):
        await client.disconnect()
    assert closed
