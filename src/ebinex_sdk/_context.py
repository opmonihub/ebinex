"""Shared dependencies and state; constructing this context never opens resources."""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from ebinex_sdk._realtime import RealtimeSupervisor
from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import AuthenticationError, StorageError
from ebinex_sdk.models import Account, AccountEnvironment, Session
from ebinex_sdk.models.readiness import ConnectionState, ReadinessSnapshot
from ebinex_sdk.storage import ProtectedStore, StorageBinding, StoredSession
from ebinex_sdk.transports.http import HttpTransport
from ebinex_sdk.transports.websocket import WebSocketTransport


class Clock(Protocol):
    def monotonic(self) -> float: ...

    def utcnow(self) -> datetime: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def utcnow(self) -> datetime:
        return datetime.now(UTC)


class SessionStore(Protocol):
    async def load(self) -> Session | None: ...

    async def save(self, session: Session) -> None: ...

    async def invalidate(self) -> None: ...


class OrderJournal(Protocol):
    """Only a protected, durable, exclusively owned journal may report available."""

    @property
    def available(self) -> bool: ...


class _ProtectedJournal:
    def __init__(self) -> None:
        self.available = False


class ClientContext:
    def __init__(
        self,
        config: ClientConfig,
        *,
        http: HttpTransport | None = None,
        websocket: WebSocketTransport | None = None,
        websocket_factory: Callable[[], WebSocketTransport] | None = None,
        clock: Clock | None = None,
        auth_store: SessionStore | None = None,
        journal: OrderJournal | None = None,
    ) -> None:
        self.config = config
        self._http = http
        self.websocket = websocket
        if websocket is not None and websocket_factory is not None:
            raise ValueError("Inject a WebSocket transport or a factory, not both.")
        self.websocket_factory = websocket_factory
        self.clock = clock if clock is not None else SystemClock()
        self.auth_store = auth_store
        self.journal = journal
        self.session: Session | None = None
        self.principal_id: str | None = None
        self.account: Account | None = None
        self.account_lock = asyncio.Lock()
        self.active_attempts: int = 0
        self.generation = 0
        self.state = ConnectionState.DISCONNECTED
        self.stomp_connected = False
        self.heartbeat_ready = False
        self.clock_ready = False
        self.subscriptions_ready = False
        self.handshake_ready = False
        self.reconciliation_ready = False
        self.proof_available = False
        self.auth_storage: ProtectedStore | None = None
        self.journal_storage: ProtectedStore | None = None
        self._owned_stores: list[ProtectedStore] = []
        self._storage_ready = False
        self._storage_lock = asyncio.Lock()
        self._protected_journal: _ProtectedJournal | None = None
        self._auth_binding: StorageBinding | None = None
        self._close_task: asyncio.Task[None] | None = None
        self._realtime: RealtimeSupervisor | None = None

    @property
    def realtime(self) -> RealtimeSupervisor:
        if self._realtime is None:
            injected = self.websocket
            self._realtime = RealtimeSupervisor(
                self,
                transport_factory=(
                    self.websocket_factory
                    if self.websocket_factory is not None
                    else (lambda: injected)
                    if injected is not None
                    else None
                ),
            )
        return self._realtime

    async def prepare_stores(self) -> None:
        """Acquire configured storage lazily; identical configs share one owner."""
        async with self._storage_lock:
            if self.state == ConnectionState.CLOSED:
                raise AuthenticationError("This client is closed; construct a new client.")
            if self._storage_ready:
                return
            auth_config = (
                self.config.auth_persistence.storage
                if self.config.auth_persistence.enabled
                else None
            )
            journal_config = self.config.order_journal.storage
            if (auth_config is not None and self.auth_store is not None) or (
                journal_config is not None and self.journal is not None
            ):
                raise StorageError("Configured and injected storage roles conflict")
            stores: list[tuple[object, ProtectedStore]] = []
            try:
                for role, settings in (("auth", auth_config), ("journal", journal_config)):
                    if settings is None:
                        continue
                    store = next(
                        (store for existing, store in stores if existing == settings), None
                    )
                    if store is None:
                        store = ProtectedStore(settings)
                        stores.append((settings, store))
                        self._owned_stores.append(store)
                        await store.open()
                    if role == "auth":
                        self.auth_storage = store
                    else:
                        self.journal_storage = store
                        self._protected_journal = _ProtectedJournal()
                        self.journal = self._protected_journal
                if self.readiness.state == ConnectionState.CLOSED:
                    raise AuthenticationError("Client closed while acquiring protected storage.")
                self._storage_ready = True
            except BaseException:
                await self._close_stores()
                raise

    async def stored_session(self) -> StoredSession | None:
        await self.prepare_stores()
        if self.auth_storage is not None:
            return await self.auth_storage.read_stored_session(allow_expired=True)
        return None

    async def save_auth(self, binding: StorageBinding, session: Session) -> None:
        if self.auth_storage is not None:
            await self.auth_storage.write_session(binding, session)
        elif self.auth_store is not None:
            await self.auth_store.save(session)
        self._auth_binding = binding

    async def clear_persisted_auth(self, binding: StorageBinding | None = None) -> None:
        if self.auth_storage is not None:
            selected = binding if binding is not None else self._auth_binding
            if selected is None:
                stored = await self.auth_storage.read_stored_session(allow_expired=True)
                selected = stored.binding if stored is not None else None
            if selected is not None:
                await self.auth_storage.invalidate_session(selected)
        elif self.auth_store is not None:
            await self.auth_store.invalidate()
        self._auth_binding = None

    async def validate_journal(self, binding: StorageBinding) -> None:
        if self.journal_storage is not None:
            entries = await self.journal_storage.list_journal(binding)
            if self._protected_journal is not None:
                self._protected_journal.available = True
            # Durable ambiguous attempts require reconciliation before future sending.
            if any(entry.state in {"DISPATCHING", "UNKNOWN", "ACCEPTED"} for entry in entries):
                self.reconciliation_ready = False

    async def _close_stores(self) -> None:
        stores, self._owned_stores = self._owned_stores, []
        if self._protected_journal is not None:
            self._protected_journal.available = False
            self.journal = None
        self.auth_storage = self.journal_storage = None
        self._protected_journal = None
        self._storage_ready = False
        first_error: BaseException | None = None
        for store in reversed(stores):
            try:
                await store.close()
            except BaseException as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error

    @property
    def http(self) -> HttpTransport:
        if self._http is None:
            from ebinex_sdk.transports.http import HttpxTransport

            self._http = HttpxTransport(
                self.config, allowed_origins=(str(self.config.sockjs_base_url),)
            )
        return self._http

    @property
    def readiness(self) -> ReadinessSnapshot:
        authenticated = self.session is not None
        if self.session is not None and self.session.expires_at is not None:
            authenticated = self.session.expires_at > self.clock.utcnow()
        return ReadinessSnapshot(
            state=self.state,
            generation=self.generation,
            authenticated=authenticated,
            test_account_confirmed=(
                self.account is not None and self.account.environment == AccountEnvironment.TEST
            ),
            stomp_connected=self.stomp_connected,
            heartbeat_ready=self.heartbeat_ready,
            clock_ready=(
                self.clock_ready and (self._realtime is None or self._realtime.broker_clock.ready)
            ),
            subscriptions_ready=self.subscriptions_ready,
            handshake_ready=self.handshake_ready,
            reconciliation_ready=self.reconciliation_ready,
            journal_available=self.journal is not None and self.journal.available,
            proof_available=self.proof_available,
            authorization_ready=(
                self.config.enable_test_orders
                and self.config.environment == AccountEnvironment.TEST
                and authenticated
                and self.session is not None
                and bool(self.session.access_token.get_secret_value().strip())
                and self.account is not None
                and self.account.environment == AccountEnvironment.TEST
                and self.state != ConnectionState.CLOSED
            ),
        )

    async def close(self) -> None:
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close_resources())
        cancelled = False
        while not self._close_task.done():
            try:
                await asyncio.shield(self._close_task)
            except asyncio.CancelledError:
                cancelled = True
        self._close_task.result()
        if cancelled:
            raise asyncio.CancelledError

    async def _close_resources(self) -> None:
        try:
            if self._realtime is not None:
                await self._realtime.stop()
        finally:
            await self._close_remaining_resources()

    async def _close_remaining_resources(self) -> None:
        self.state = ConnectionState.CLOSED
        self.generation += 1
        self.stomp_connected = False
        self.heartbeat_ready = False
        self.clock_ready = False
        self.subscriptions_ready = False
        self.handshake_ready = False
        self.reconciliation_ready = False
        self.session = None
        self.principal_id = None
        self.account = None
        try:
            if self.websocket is not None:
                await self.websocket.close()
        finally:
            try:
                if self._http is not None:
                    await self._http.close()
            finally:
                async with self._storage_lock:
                    await self._close_stores()
