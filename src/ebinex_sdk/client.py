import asyncio
from collections.abc import Callable
from types import TracebackType
from typing import Self

from ebinex_sdk._context import ClientContext, Clock, OrderJournal, SessionStore
from ebinex_sdk.config import ClientConfig, Credentials
from ebinex_sdk.models.readiness import ReadinessSnapshot
from ebinex_sdk.services import AccountService, AuthService, MarketService, OrderService
from ebinex_sdk.transports.http import HttpTransport
from ebinex_sdk.transports.websocket import WebSocketTransport


class EbinexClient:
    """Cliente TEST com consultas nativas e ciclo de vida realtime supervisionado."""

    def __init__(
        self,
        credentials: Credentials | None = None,
        config: ClientConfig | None = None,
        *,
        http: HttpTransport | None = None,
        websocket: WebSocketTransport | None = None,
        websocket_factory: Callable[[], WebSocketTransport] | None = None,
        clock: Clock | None = None,
        auth_store: SessionStore | None = None,
        journal: OrderJournal | None = None,
    ) -> None:
        self.config = config if config is not None else ClientConfig()
        self._credentials = credentials
        self._connect_lock = asyncio.Lock()
        self._context = ClientContext(
            self.config,
            http=http,
            websocket=websocket,
            websocket_factory=websocket_factory,
            clock=clock,
            auth_store=auth_store,
            journal=journal,
        )
        self.auth = AuthService(self.config, context=self._context)
        self.accounts = AccountService(self.config, context=self._context)
        self.market = MarketService(self.config, context=self._context)
        self.orders = OrderService(self.config, context=self._context)
        self.orders._execution.market = self.market
        self.orders._execution.accounts = self.accounts

    @property
    def is_connected(self) -> bool:
        return self._context.stomp_connected

    @property
    def readiness(self) -> ReadinessSnapshot:
        return self._context.readiness

    async def connect(self) -> None:
        async with self._connect_lock:
            started = self._context.clock.monotonic()
            try:
                if self._context._realtime is None:
                    await self.auth.authenticate(self._credentials)
                    await self.market.list_assets()
                self.orders._execution.install()
                await self._context.realtime.start()
                if self.config.enable_test_orders and not self._context.reconciliation_ready:
                    supervisor = self._context.realtime
                    generation = self._context.generation
                    await supervisor._resume_probe()
                    await supervisor._clock_probe()
                    reconciled = await self.orders._execution.recover()
                    supervisor._check_generation(generation)
                    self._context.reconciliation_ready = reconciled
                elapsed = round((self._context.clock.monotonic() - started) * 1000)
                self.orders._execution._metric("startup_ms", elapsed, total=False)
                self.orders._execution._metric("readiness_ms", elapsed, total=False)
            except BaseException:
                await self.disconnect()
                raise

    async def disconnect(self) -> None:
        try:
            try:
                await self.orders._execution.close()
            finally:
                await self.market._stop_refresh()
        finally:
            await self._context.close()

    async def __aenter__(self) -> Self:
        try:
            await self.connect()
        except BaseException:
            await self.disconnect()
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.disconnect()
