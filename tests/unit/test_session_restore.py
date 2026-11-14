"""Synthetic HTTP + actual encrypted storage, never broker traffic."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from test_realtime import FakeTransport

from ebinex_sdk import ClientConfig, Credentials, EbinexClient, Session
from ebinex_sdk.config import AuthPersistenceConfig, OrderJournalConfig, ProtectedStorageConfig
from ebinex_sdk.exceptions import AuthenticationError, StorageError
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.models.order import OrderRequest
from ebinex_sdk.models.readiness import ConnectionState
from ebinex_sdk.storage import (
    JournalEntry,
    ProtectedStore,
    StorageBinding,
    protect_private_path,
)
from ebinex_sdk.transports.http import HttpxTransport


def binding() -> StorageBinding:
    return StorageBinding(identity="synthetic-principal", account_id="synthetic-test")


def config(tmp_path: Path, *, journal: bool = False) -> ClientConfig:
    key = tmp_path / "synthetic.storage-key"
    key.write_bytes(bytes(range(32)))
    protect_private_path(key, directory=False)
    storage = ProtectedStorageConfig(data_directory=tmp_path / "data", key_file=key)
    return ClientConfig(
        auth_persistence=AuthPersistenceConfig(enabled=True, storage=storage),
        order_journal=OrderJournalConfig(storage=storage if journal else None),
    )


def entry() -> JournalEntry:
    return JournalEntry(
        signal_id="synthetic-signal",
        client_order_id="synthetic-client-order",
        intent_hash="a" * 64,
        state="UNKNOWN",
        generation=1,
        request=OrderRequest(
            symbol="SYNTHETIC", direction=Direction.CALL, investment=Decimal("10"), timeframe="M1"
        ),
        intended_entry_at=datetime(2030, 1, 1, tzinfo=UTC),
    )


async def seed(settings: ClientConfig, *, expired: bool = False, journal: bool = False) -> None:
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    await store.write_session(
        binding(),
        Session(
            access_token=SecretStr("synthetic-token"),
            expires_at=(datetime.now(UTC) + timedelta(minutes=-1 if expired else 10)),
        ),
    )
    if journal:
        await store.write_journal(binding(), entry())
    await store.close()


def account_rows() -> list[dict[str, object]]:
    return [
        {
            "id": "synthetic-test",
            "environment": "TEST",
            "userRole": "REGULAR",
            "defaultCoinBalance": 10,
        }
    ]


def handler(paths: list[str]) -> Any:
    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        if request.url.path == "/users":
            assert request.headers["accountId"] == "synthetic-test"
            return httpx.Response(200, json={"id": "synthetic-principal", "email": "discard"})
        assert request.url.path == "/users/listAccounts"
        return httpx.Response(200, json=account_rows())

    return respond


async def test_restore_validates_principal_and_test_without_credentials(tmp_path: Path) -> None:
    settings = config(tmp_path, journal=True)
    await seed(settings, journal=True)
    paths: list[str] = []
    client = EbinexClient(
        config=settings,
        http=HttpxTransport(settings, transport=httpx.MockTransport(handler(paths))),
    )
    try:
        restored = await client.auth.restore()
        assert restored is not None
        assert paths == ["/users", "/users/listAccounts"]
        assert client._context.principal_id == "synthetic-principal"
        assert client._context.account is not None
        assert client._context.account.id == "synthetic-test"
        assert client.readiness.authenticated and client.readiness.test_account_confirmed
        assert not client.is_connected and not client.readiness.orders_ready
        assert client._context.auth_storage is client._context.journal_storage
    finally:
        await client.disconnect()
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    assert await store.read_session(binding()) is not None
    assert await store.read_journal(binding(), entry().signal_id) == entry()
    await store.close()


@pytest.mark.parametrize("fault", ["revoked", "principal", "account", "expired"])
async def test_invalid_restore_removes_auth_only_and_never_logs_in_implicitly(
    tmp_path: Path, fault: str
) -> None:
    settings = config(tmp_path, journal=True)
    await seed(settings, expired=fault == "expired", journal=True)
    paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.url.path != "/auth/login"
        if fault == "revoked":
            return httpx.Response(401)
        if request.url.path == "/users":
            return httpx.Response(
                200, json={"id": "other" if fault == "principal" else "synthetic-principal"}
            )
        return httpx.Response(200, json=[] if fault == "account" else account_rows())

    client = EbinexClient(
        config=settings, http=HttpxTransport(settings, transport=httpx.MockTransport(respond))
    )
    try:
        with pytest.raises(AuthenticationError):
            await client.auth.restore()
        assert client._context.session is None
        assert client.readiness.state == ConnectionState.AUTH_REQUIRED
        assert client._context.generation > 0
        if fault == "expired":
            assert paths == []
    finally:
        await client.disconnect()
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    assert await store.read_stored_session() is None
    assert await store.read_journal(binding(), entry().signal_id) == entry()
    await store.close()


async def test_explicit_credentials_login_once_after_revocation(tmp_path: Path) -> None:
    settings = config(tmp_path)
    await seed(settings)
    paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/users":
            return httpx.Response(401)
        if request.url.path == "/auth/login":
            return httpx.Response(
                200,
                json={
                    "token": "replacement-synthetic-token",
                    "user": {"id": "synthetic-principal"},
                    "accounts": [{**account_rows()[0], "userId": "synthetic-principal"}],
                },
            )
        return httpx.Response(200, json=account_rows())

    client = EbinexClient(
        config=settings, http=HttpxTransport(settings, transport=httpx.MockTransport(respond))
    )
    try:
        result = await client.auth.authenticate(
            Credentials(email="fake@example.invalid", password=SecretStr("fake"))
        )
        assert result.access_token.get_secret_value() == "replacement-synthetic-token"
        assert paths == ["/users", "/auth/login", "/users/listAccounts"]
        await client.auth.invalidate_local()
        assert client.readiness.state == ConnectionState.AUTH_REQUIRED
    finally:
        await client.disconnect()


async def test_wrong_key_blocks_before_network_and_no_login_fallback(tmp_path: Path) -> None:
    settings = config(tmp_path)
    await seed(settings)
    assert settings.auth_persistence.storage is not None
    settings.auth_persistence.storage.key_file.write_bytes(b"x" * 32)
    paths: list[str] = []
    client = EbinexClient(
        config=settings,
        http=HttpxTransport(settings, transport=httpx.MockTransport(handler(paths))),
    )
    try:
        with pytest.raises(StorageError):
            await client.auth.authenticate(
                Credentials(email="fake@example.invalid", password=SecretStr("fake"))
            )
        assert paths == []
        assert not client.readiness.authenticated
    finally:
        await client.disconnect()


async def test_connect_restores_synchronizes_queries_and_preserves_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = config(tmp_path)
    await seed(settings)
    client = EbinexClient(
        config=settings,
        http=HttpxTransport(settings, transport=httpx.MockTransport(handler([]))),
        websocket=FakeTransport(),
    )

    async def inventory() -> tuple[object, ...]:
        return ()

    monkeypatch.setattr(client.market, "list_assets", inventory)
    try:
        await client.connect()
        assert client.is_connected
        assert not client.readiness.orders_ready
    finally:
        await client.disconnect()
    assert client.readiness.state == ConnectionState.CLOSED
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    assert await store.read_session(binding()) is not None
    await store.close()


async def test_cancelled_restore_cannot_publish_after_disconnect(tmp_path: Path) -> None:
    settings = config(tmp_path)
    await seed(settings)
    started = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    client = EbinexClient(
        config=settings, http=HttpxTransport(settings, transport=httpx.MockTransport(respond))
    )
    task = asyncio.create_task(client.auth.restore())
    await asyncio.wait_for(started.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await client.disconnect()
    assert client._context.session is None
    assert client.readiness.state == ConnectionState.CLOSED
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    assert await store.read_session(binding()) is not None
    await store.close()


async def test_disconnect_stops_refresh_before_closing_transport(tmp_path: Path) -> None:
    settings = config(tmp_path)
    await seed(settings)
    client = EbinexClient(
        config=settings, http=HttpxTransport(settings, transport=httpx.MockTransport(handler([])))
    )
    await client.auth.restore()
    stopped = asyncio.Event()

    async def refresh() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    task = asyncio.create_task(refresh())
    client.market._refresh_task = task
    await asyncio.sleep(0)
    await client.disconnect()
    assert stopped.is_set() and task.done()
    assert client.market._refresh_task is None
    await client.disconnect()


async def test_direct_login_persists_only_after_confirming_test(tmp_path: Path) -> None:
    settings = config(tmp_path)

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            return httpx.Response(
                200,
                json={
                    "token": "synthetic-token",
                    "user": {"id": "synthetic-principal"},
                    "accounts": [{**account_rows()[0], "userId": "synthetic-principal"}],
                },
            )
        return httpx.Response(200, json=account_rows())

    client = EbinexClient(
        config=settings, http=HttpxTransport(settings, transport=httpx.MockTransport(respond))
    )
    await client.auth.login(Credentials(email="fake@example.invalid", password=SecretStr("fake")))
    await client.disconnect()
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    assert await store.read_session(binding()) is not None
    await store.close()


async def test_default_authentication_does_not_create_stores() -> None:
    client = EbinexClient()
    assert client._context._http is None
    with pytest.raises(AuthenticationError):
        await client.auth.authenticate()
    assert client._context._owned_stores == []
    assert client._context._http is None
    await client.disconnect()


async def test_legacy_injected_session_store_can_be_server_validated() -> None:
    class MemoryStore:
        def __init__(self) -> None:
            self.saved: Session | None = Session(access_token=SecretStr("synthetic-token"))

        async def load(self) -> Session | None:
            return self.saved

        async def save(self, session: Session) -> None:
            self.saved = session

        async def invalidate(self) -> None:
            self.saved = None

    injected = MemoryStore()
    paths: list[str] = []
    settings = ClientConfig()
    client = EbinexClient(
        config=settings,
        auth_store=injected,
        http=HttpxTransport(settings, transport=httpx.MockTransport(handler(paths))),
    )
    try:
        assert await client.auth.restore() is not None
        assert paths == ["/users/listAccounts", "/users", "/users/listAccounts"]
        await client.auth.invalidate_local()
        assert injected.saved is None
    finally:
        await client.disconnect()


async def test_repeated_disconnect_cancellation_waits_for_store_release(tmp_path: Path) -> None:
    settings = config(tmp_path)
    await seed(settings)
    entered, release = asyncio.Event(), asyncio.Event()

    class ClosingTransport(HttpxTransport):
        async def close(self) -> None:
            entered.set()
            await release.wait()
            await super().close()

    client = EbinexClient(
        config=settings, http=ClosingTransport(settings, transport=httpx.MockTransport(handler([])))
    )
    await client.auth.restore()
    closing = asyncio.create_task(client.disconnect())
    await asyncio.wait_for(entered.wait(), timeout=5)
    closing.cancel()
    await asyncio.sleep(0)
    closing.cancel()
    await asyncio.sleep(0)
    assert not closing.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await closing
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    await store.close()
    assert client.readiness.state == ConnectionState.CLOSED


async def test_partial_storage_startup_failure_releases_first_owner(tmp_path: Path) -> None:
    settings = config(tmp_path)
    assert settings.auth_persistence.storage is not None
    missing = ProtectedStorageConfig(
        data_directory=tmp_path / "journal", key_file=tmp_path / "absent"
    )
    settings = settings.model_copy(update={"order_journal": OrderJournalConfig(storage=missing)})
    client = EbinexClient(config=settings)
    with pytest.raises(StorageError):
        await client.auth.restore()
    assert settings.auth_persistence.storage is not None
    store = ProtectedStore(settings.auth_persistence.storage)
    await store.open()
    await store.close()
    assert client._context.auth_storage is None
    await client.disconnect()
