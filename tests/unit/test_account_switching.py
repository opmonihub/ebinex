"""Account switches use real encrypted journals with synthetic TEST accounts."""

import asyncio
import threading
from pathlib import Path

import httpx
import pytest
from test_session_restore import account_rows, binding, config, entry, seed

from ebinex_sdk import AuthenticationError, EbinexClient, OrderError, StorageError, TransportError
from ebinex_sdk.services._accounts import invalidate_auth
from ebinex_sdk.storage import StorageBinding
from ebinex_sdk.transports.http import HttpxTransport

NEW = StorageBinding(identity="synthetic-principal", account_id="synthetic-test-two")


async def switched_client(tmp_path: Path) -> EbinexClient:
    settings = config(tmp_path, journal=True)
    await seed(settings)

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path == "/users":
            return httpx.Response(200, json={"id": "synthetic-principal"})
        assert request.url.path == "/users/listAccounts"
        return httpx.Response(
            200,
            json=[
                *account_rows(),
                {"id": NEW.account_id, "environment": "TEST", "userRole": "REGULAR"},
                {"id": "synthetic-real", "environment": "REAL", "userRole": "REGULAR"},
            ],
        )

    client = EbinexClient(
        config=settings, http=HttpxTransport(settings, transport=httpx.MockTransport(respond))
    )
    await client.auth.restore()
    return client


async def test_switch_rebinds_stores_and_preserves_previous_terminal_journal(
    tmp_path: Path,
) -> None:
    client = await switched_client(tmp_path)
    try:
        ctx = client._context
        store = ctx.journal_storage
        assert store is not None
        terminal = entry().model_copy(update={"state": "TERMINAL"})
        await store.write_journal(binding(), terminal)
        before = ctx.generation
        selected = await client.accounts.select(NEW.account_id)
        assert selected.id == NEW.account_id
        assert ctx.generation == before + 1
        assert ctx._auth_binding == NEW
        assert not client.readiness.orders_ready
        assert not client.readiness.reconciliation_ready
        stored = await store.read_stored_session()
        assert stored is not None and stored.binding == NEW
        assert await store.list_journal(binding()) == (terminal,)
        assert await store.list_journal(NEW) == ()
        assert ctx.websocket is None
    finally:
        await client.disconnect()


@pytest.mark.parametrize("state", ["INTENDED", "DISPATCHING", "UNKNOWN", "ACCEPTED"])
async def test_unresolved_previous_journal_blocks_switch_without_mutation(
    tmp_path: Path,
    state: str,
) -> None:
    client = await switched_client(tmp_path)
    try:
        ctx = client._context
        store = ctx.journal_storage
        assert store is not None
        record = entry().model_copy(update={"state": state})
        await store.write_journal(binding(), record)
        before = ctx.account, ctx.generation, ctx._auth_binding
        with pytest.raises(OrderError):
            await client.accounts.select(NEW.account_id)
        assert (ctx.account, ctx.generation, ctx._auth_binding) == before
        assert await store.list_journal(binding()) == (record,)
        assert ctx.websocket is None
    finally:
        await client.disconnect()


async def test_corrupted_destination_journal_does_not_replace_current_account(
    tmp_path: Path,
) -> None:
    client = await switched_client(tmp_path)
    try:
        ctx = client._context
        store = ctx.journal_storage
        assert store is not None
        await store.write_journal(NEW, entry().model_copy(update={"state": "TERMINAL"}))
        store._journal_path(NEW).write_bytes(b"synthetic-corrupted-record")
        before = ctx.account, ctx.generation, ctx._auth_binding
        with pytest.raises(StorageError):
            await client.accounts.select(NEW.account_id)
        assert (ctx.account, ctx.generation, ctx._auth_binding) == before
    finally:
        await client.disconnect()


async def test_real_and_in_memory_active_attempts_never_switch_or_publish(tmp_path: Path) -> None:
    client = await switched_client(tmp_path)
    try:
        ctx = client._context
        before = ctx.account, ctx.generation, ctx._auth_binding
        with pytest.raises(AuthenticationError):
            await client.accounts.select("synthetic-real")
        ctx.active_attempts = 1
        with pytest.raises(OrderError):
            await client.accounts.select(NEW.account_id)
        assert (ctx.account, ctx.generation, ctx._auth_binding) == before
        assert ctx.websocket is None
    finally:
        await client.disconnect()


@pytest.mark.parametrize("cancel", [False, True])
async def test_binding_write_settles_coherently_on_cancellation_or_generation_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cancel: bool,
) -> None:
    client = await switched_client(tmp_path)
    ctx = client._context
    store = ctx.auth_storage
    assert store is not None
    writing = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    original = store._write

    def delayed_write(target: Path, plaintext: bytes) -> None:
        if target.name == "session.ebs":
            loop.call_soon_threadsafe(writing.set)
            assert release.wait(5)
        original(target, plaintext)

    monkeypatch.setattr(store, "_write", delayed_write)
    pending = asyncio.create_task(client.accounts.select(NEW.account_id))
    try:
        await asyncio.wait_for(writing.wait(), 2)
        if cancel:
            pending.cancel()
        else:
            ctx.generation += 1
        release.set()
        with pytest.raises(asyncio.CancelledError if cancel else TransportError):
            await pending
        persisted = await store.read_stored_session()
        if cancel:
            # Once persistence starts, cancellation waits for the whole commit.
            assert ctx.account is not None and ctx.account.id == NEW.account_id
            assert ctx._auth_binding == NEW
            assert persisted is not None and persisted.binding == NEW
            await client.auth.invalidate_local()  # Must not fail with binding mismatch.
        else:
            assert ctx.session is None and ctx.account is None
            assert persisted is None
    finally:
        release.set()
        await client.disconnect()


async def test_revocation_while_reading_old_journal_cannot_return_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = await switched_client(tmp_path)
    ctx = client._context
    store = ctx.journal_storage
    assert store is not None
    reading, release = asyncio.Event(), asyncio.Event()
    original = store.list_journal

    async def delayed_read(selected: StorageBinding):
        reading.set()
        await release.wait()
        return await original(selected)

    monkeypatch.setattr(store, "list_journal", delayed_read)
    pending = asyncio.create_task(client.accounts.select(NEW.account_id))
    try:
        await asyncio.wait_for(reading.wait(), 2)
        invalidate_auth(ctx)
        release.set()
        with pytest.raises(TransportError):
            await pending
        assert ctx.account is None and ctx.session is None
    finally:
        release.set()
        await client.disconnect()
