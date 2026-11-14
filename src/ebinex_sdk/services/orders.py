"""Durable TEST execution and bounded authoritative history lookup."""

import asyncio
import math
import re
from asyncio import sleep
from dataclasses import dataclass, field

from ebinex_sdk._context import ClientContext
from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import (
    AuthenticationError,
    OrderError,
    TransportError,
)
from ebinex_sdk.models import AccountEnvironment, Order, OrderRequest, OrderTiming
from ebinex_sdk.models.reconciliation import (
    ReconciliationInconclusiveError,
    ReconciliationResult,
    ReconciliationStatus,
)
from ebinex_sdk.services._accounts import authentication_headers, invalidate_auth
from ebinex_sdk.services._base import Service
from ebinex_sdk.services._execution import ExecutionDiagnostics, OrderExecution
from ebinex_sdk.services._history import (
    HISTORY_STATUSES,
    TERMINAL_STATUSES,
    classify_reconciliation,
    merge_orders,
    parse_history,
)


@dataclass(frozen=True)
class _HistorySearch:
    orders: tuple[Order, ...] = field(default=(), repr=False)
    pages: int = 0
    complete: bool = False


def _tokens(values: tuple[str, ...] | None, *, timeframe: bool = False) -> tuple[str, ...]:
    if not isinstance(values, tuple) or not values or len(values) > 100:
        raise OrderError("Explicit bounded history filters are required.")
    if any(
        not isinstance(value, str)
        or not value
        or value.strip() != value
        or "," in value
        or any(ord(c) < 32 for c in value)
        or (timeframe and re.fullmatch(r"[SMHDW][1-9][0-9]*", value) is None)
        for value in values
    ) or len(set(values)) != len(values):
        raise OrderError("Invalid history filter.")
    return values


def _bound(value: int, maximum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise OrderError("History search bounds are invalid.")


def _duration(value: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise OrderError("History timeout must be finite and positive.")


class OrderService(Service):
    def __init__(self, config: ClientConfig, *, context: ClientContext | None = None) -> None:
        super().__init__(config, context=context)
        self._execution = OrderExecution(self)

    @property
    def diagnostics(self) -> ExecutionDiagnostics:
        return self._execution.diagnostics

    async def place(self, request: OrderRequest, *, timing: OrderTiming | None = None) -> Order:
        return await self._execution.place(request, timing)

    def _history_scope(self) -> tuple[int, int, str, dict[str, str]]:
        headers = authentication_headers(self._context)
        account = self._context.account
        if account is None or account.environment != AccountEnvironment.TEST:
            raise AuthenticationError("A confirmed TEST account is required for order history.")
        headers["accountId"] = account.id
        return self._context.generation, id(self._context.session), account.id, headers

    def _assert_history_scope(self, scope: tuple[int, int, str, dict[str, str]]) -> None:
        current = self._history_scope()
        if current[:3] != scope[:3]:
            raise TransportError("Historical response belongs to an obsolete context.")

    async def _search(
        self,
        *,
        symbols: tuple[str, ...] | None,
        timeframes: tuple[str, ...],
        statuses: tuple[str, ...],
        limit: int,
        page_size: int,
        max_pages: int,
        timeout: float,  # noqa: ASYNC109 - enforced with asyncio.timeout below.
    ) -> _HistorySearch:
        symbols = _tokens(symbols)
        timeframes = _tokens(timeframes, timeframe=True)
        statuses = _tokens(statuses)
        if any(status not in HISTORY_STATUSES for status in statuses):
            raise OrderError("Unsupported historical status filter.")
        _bound(limit, 10000)
        _bound(page_size, 1000)
        _bound(max_pages, 100)
        _duration(timeout)
        scope = self._history_scope()
        orders: tuple[Order, ...] = ()
        pages = 0
        complete = False
        try:
            async with asyncio.timeout(timeout):
                for page in range(max_pages):
                    self._assert_history_scope(scope)
                    try:
                        document = await self._context.http.request(
                            "GET",
                            "/orders",
                            params={
                                "candleTimeFrames": ",".join(timeframes),
                                "symbols": ",".join(symbols),
                                "statuses": ",".join(statuses),
                                "page": str(page),
                                "size": str(page_size),
                            },
                            headers=scope[3],
                        )
                    except AuthenticationError:
                        if (
                            self._context.generation == scope[0]
                            and id(self._context.session) == scope[1]
                        ):
                            invalidate_auth(self._context)
                            await self._context.clear_persisted_auth()
                        raise
                    self._assert_history_scope(scope)
                    rows = parse_history(document, account_id=scope[2])
                    if len(rows) > page_size or any(
                        order.request is None
                        or order.request.symbol not in symbols
                        or order.request.timeframe not in timeframes
                        or order.status not in statuses
                        for order in rows
                    ):
                        raise TransportError(
                            "Historical response does not respect explicit filters."
                        )
                    pages += 1
                    previous_count = len(orders)
                    orders = merge_orders(orders, rows)
                    if len(rows) < page_size:
                        complete = True
                        break
                    if len(orders) >= limit or len(orders) == previous_count:
                        break
        except TimeoutError:
            pass  # A budget expiring is partial evidence, never proof of absence.
        return _HistorySearch(orders=orders[:limit], pages=pages, complete=complete)

    async def history(
        self,
        *,
        limit: int = 100,
        symbols: tuple[str, ...] | None = None,
        timeframes: tuple[str, ...] = ("M1",),
        statuses: tuple[str, ...] = HISTORY_STATUSES,
        page_size: int = 100,
        max_pages: int = 10,
        timeout: float = 10.0,  # noqa: ASYNC109 - shared whole-search budget.
    ) -> tuple[Order, ...]:
        search = await self._search(
            symbols=symbols,
            timeframes=timeframes,
            statuses=statuses,
            limit=limit,
            page_size=page_size,
            max_pages=max_pages,
            timeout=timeout,
        )
        return tuple([await self._execution.ingest(order) for order in search.orders])

    async def reconcile(
        self,
        *,
        broker_order_id: str | None = None,
        client_order_id: str | None = None,
        symbols: tuple[str, ...] | None = None,
        timeframes: tuple[str, ...] = ("M1",),
        page_size: int = 100,
        max_pages: int = 10,
        timeout: float = 10.0,  # noqa: ASYNC109 - shared whole-search budget.
    ) -> ReconciliationResult:
        if (broker_order_id is None and client_order_id is None) or any(
            value is not None and (not isinstance(value, str) or not value.strip())
            for value in (broker_order_id, client_order_id)
        ):
            raise OrderError("An exact broker or client order identity is required.")
        scope = self._history_scope()
        search = await self._search(
            symbols=symbols,
            timeframes=timeframes,
            statuses=HISTORY_STATUSES,
            limit=10000,
            page_size=page_size,
            max_pages=max_pages,
            timeout=timeout,
        )
        self._assert_history_scope(scope)
        result = classify_reconciliation(
            search.orders,
            account_id=scope[2],
            broker_order_id=broker_order_id,
            client_order_id=client_order_id,
            complete=search.complete,
            pages_examined=search.pages,
        )
        if result.order is not None:
            result = result.model_copy(update={"order": await self._execution.ingest(result.order)})
        return result

    async def get(
        self,
        order_id: str,
        *,
        symbols: tuple[str, ...] | None = None,
        timeframes: tuple[str, ...] = ("M1",),
        page_size: int = 100,
        max_pages: int = 10,
        timeout: float = 10.0,  # noqa: ASYNC109 - shared whole-search budget.
    ) -> Order:
        cached = self._execution.cached(order_id)
        if cached is not None:
            scope = self._history_scope()
            if cached.account_id != scope[2]:
                raise TransportError("Cached order belongs to another TEST account.")
            if cached.status in TERMINAL_STATUSES:
                return cached
        result = await self.reconcile(
            broker_order_id=order_id,
            symbols=symbols,
            timeframes=timeframes,
            page_size=page_size,
            max_pages=max_pages,
            timeout=timeout,
        )
        if result.status == ReconciliationStatus.CONFIRMED and result.order is not None:
            return result.order
        if cached is not None:
            return cached
        raise ReconciliationInconclusiveError(result)

    async def wait_result(
        self,
        order_id: str,
        *,
        symbols: tuple[str, ...] | None = None,
        timeframes: tuple[str, ...] = ("M1",),
        page_size: int = 100,
        max_pages: int = 10,
        timeout: float = 10.0,  # noqa: ASYNC109 - shared whole-search budget.
        poll_interval: float = 0.5,
        max_polls: int = 10,
    ) -> Order:
        _duration(timeout)
        _duration(poll_interval)
        _bound(max_polls, 100)
        scope = self._history_scope()
        deadline = asyncio.get_running_loop().time() + timeout
        last = ReconciliationResult(
            status=ReconciliationStatus.INCONCLUSIVE, reason="no_authoritative_match"
        )
        pages = 0
        try:
            async with asyncio.timeout(timeout):
                for poll in range(max_polls):
                    self._assert_history_scope(scope)
                    cached = self._execution.cached(order_id)
                    if cached is not None and cached.status in TERMINAL_STATUSES:
                        return cached
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        break
                    result = await self.reconcile(
                        broker_order_id=order_id,
                        symbols=symbols,
                        timeframes=timeframes,
                        page_size=page_size,
                        max_pages=max_pages,
                        timeout=remaining,
                    )
                    pages += result.pages_examined
                    if result.order is not None:
                        if result.order.status in TERMINAL_STATUSES:
                            return result.order
                        last = ReconciliationResult(
                            status=ReconciliationStatus.INCONCLUSIVE,
                            reason="terminal_not_observed",
                            order=result.order,
                            complete=result.complete,
                            pages_examined=pages,
                        )
                    elif last.order is None:
                        last = result.model_copy(update={"pages_examined": pages})
                    if poll + 1 < max_polls:
                        await sleep(poll_interval)
        except TimeoutError:
            pass
        raise ReconciliationInconclusiveError(last)
