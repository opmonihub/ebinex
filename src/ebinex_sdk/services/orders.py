"""Durable TEST execution and bounded authoritative history lookup."""

import asyncio
import math
import re
from asyncio import sleep
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

from ebinex_sdk._context import ClientContext
from ebinex_sdk.config import Config
from ebinex_sdk.exceptions import (
    AuthError,
    OrderError,
    TransportError,
)
from ebinex_sdk.models import Direction, Environment, Order, OrderRequest, Timing
from ebinex_sdk.models.reconcile import (
    InconclusiveError,
    ReconcileResult,
    ReconcileStatus,
)
from ebinex_sdk.models.report import (
    CandleSlice,
    Filters,
    ReportPage,
    RevenuePoint,
    Stats,
)
from ebinex_sdk.services._accounts import authentication_headers, invalidate_auth
from ebinex_sdk.services._base import Service
from ebinex_sdk.services._execution import Executor, Metrics
from ebinex_sdk.services._history import (
    HISTORY_STATUSES,
    TERMINAL_STATUSES,
    classify_reconciliation,
    merge_orders,
    parse_history,
)
from ebinex_sdk.services._report import (
    parse_candles_composition,
    parse_operation_filters,
    parse_operations_report,
    parse_operations_revenue,
    parse_operations_statistics,
)

DEFAULT_HISTORY_TIMEFRAMES = ("M1", "M5", "M15")
_REPORT_MODES = frozenset(
    {"OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME", "OPTION_PREDICTION"}
)
_REPORT_SOURCES = frozenset({"ALL", "MANUAL", "GPTRADER"})
_REPORT_SORT_FIELDS = frozenset(
    {
        "createdAt",
        "candleStartTime",
        "symbol",
        "candleTimeFrame",
        "orderDirection",
        "investment",
        "refund",
        "accept",
        "result",
        "cop",
        "ccp",
        "status",
    }
)
_ORDER_ID_PATH = re.compile(r"[A-Za-z0-9_-]+\Z")


@dataclass(frozen=True)
class _HistorySearch:
    orders: tuple[Order, ...] = field(default=(), repr=False)
    pages: int = 0
    complete: bool = False


def _tokens(values: tuple[str, ...] | None, *, timeframe: bool = False) -> tuple[str, ...]:
    if not isinstance(values, tuple) or not values or len(values) > 200:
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
    def __init__(self, config: Config, *, context: ClientContext | None = None) -> None:
        super().__init__(config, context=context)
        self._execution = Executor(self)

    @property
    def metrics(self) -> Metrics:
        return self._execution.metrics

    async def place(self, request: OrderRequest, *, timing: Timing | None = None) -> Order:
        return await self._execution.place(request, timing)

    def _history_scope(self) -> tuple[int, int, str, dict[str, str]]:
        headers = authentication_headers(self._context)
        account = self._context.account
        if account is None or account.environment != Environment.TEST:
            raise AuthError("A confirmed TEST account is required for order history.")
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
        timeframes: tuple[str, ...] | None,
        statuses: tuple[str, ...],
        limit: int,
        page_size: int,
        max_pages: int,
        timeout: float,  # noqa: ASYNC109 - enforced with asyncio.timeout below.
    ) -> _HistorySearch:
        resolved_symbols = _tokens(symbols) if symbols is not None else None
        resolved_timeframes = (
            _tokens(timeframes, timeframe=True)
            if timeframes is not None
            else DEFAULT_HISTORY_TIMEFRAMES
        )
        statuses = _tokens(statuses)
        if any(status not in HISTORY_STATUSES for status in statuses):
            raise OrderError("Unsupported historical status filter.")
        _bound(limit, 10000)
        _bound(page_size, 1000)
        _bound(max_pages, 100)
        _duration(timeout)
        scope = self._history_scope()
        if resolved_symbols is None:
            assets = await self._execution.market.assets(mode=None)
            self._assert_history_scope(scope)
            resolved_symbols = tuple(asset.symbol for asset in assets)
            if not resolved_symbols:
                raise OrderError("No symbols available in current inventory for order history.")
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
                                "candleTimeFrames": ",".join(resolved_timeframes),
                                "symbols": ",".join(resolved_symbols),
                                "statuses": ",".join(statuses),
                                "page": str(page),
                                "size": str(page_size),
                            },
                            headers=scope[3],
                        )
                    except AuthError:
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
                        or order.request.symbol not in resolved_symbols
                        or order.request.timeframe not in resolved_timeframes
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
        timeframes: tuple[str, ...] | None = None,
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
        timeframes: tuple[str, ...] | None = None,
        page_size: int = 100,
        max_pages: int = 10,
        timeout: float = 10.0,  # noqa: ASYNC109 - shared whole-search budget.
    ) -> ReconcileResult:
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
        timeframes: tuple[str, ...] | None = None,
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
            if cached.request is not None:
                if symbols is None:
                    symbols = (cached.request.symbol,)
                if timeframes is None:
                    timeframes = (cached.request.timeframe,)
        result = await self.reconcile(
            broker_order_id=order_id,
            symbols=symbols,
            timeframes=timeframes,
            page_size=page_size,
            max_pages=max_pages,
            timeout=timeout,
        )
        if result.status == ReconcileStatus.CONFIRMED and result.order is not None:
            return result.order
        if cached is not None:
            return cached
        raise InconclusiveError(result)

    async def wait(
        self,
        order_id: str,
        *,
        symbols: tuple[str, ...] | None = None,
        timeframes: tuple[str, ...] | None = None,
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
        last = ReconcileResult(status=ReconcileStatus.INCONCLUSIVE, reason="no_authoritative_match")
        pages = 0
        try:
            async with asyncio.timeout(timeout):
                for poll in range(max_polls):
                    self._assert_history_scope(scope)
                    cached = self._execution.cached(order_id)
                    if cached is not None:
                        if cached.status in TERMINAL_STATUSES:
                            return cached
                        if cached.request is not None:
                            if symbols is None:
                                symbols = (cached.request.symbol,)
                            if timeframes is None:
                                timeframes = (cached.request.timeframe,)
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
                        last = ReconcileResult(
                            status=ReconcileStatus.INCONCLUSIVE,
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
        raise InconclusiveError(last)

    def _report_params(
        self,
        *,
        date_from: date | None,
        date_to: date | None,
        symbols: tuple[str, ...] | None,
        statuses: tuple[str, ...] | None,
        directions: tuple[Direction, ...] | None,
        modes: tuple[str, ...] | None,
        source: str,
    ) -> dict[str, str]:
        if date_from is not None and (type(date_from) is not date):
            raise OrderError("Report date_from must be a calendar date.")
        if date_to is not None and (type(date_to) is not date):
            raise OrderError("Report date_to must be a calendar date.")
        today = self._context.clock.utcnow().date()
        resolved_to = date_to if date_to is not None else today
        resolved_from = date_from if date_from is not None else resolved_to - timedelta(days=10)
        if resolved_from > resolved_to:
            raise OrderError("Report date_from must not exceed date_to.")
        params: dict[str, str] = {
            "environment": "TEST",
            "dateFrom": resolved_from.isoformat(),
            "dateTo": resolved_to.isoformat(),
        }
        if symbols is not None:
            params["symbols"] = ",".join(_tokens(symbols))
        if statuses is not None:
            checked_statuses = _tokens(statuses)
            if any(status not in HISTORY_STATUSES for status in checked_statuses):
                raise OrderError("Unsupported historical status filter.")
            params["statuses"] = ",".join(checked_statuses)
        if directions is not None:
            if (
                not isinstance(directions, tuple)
                or not directions
                or any(not isinstance(item, Direction) for item in directions)
                or len(set(directions)) != len(directions)
            ):
                raise OrderError("Invalid operation direction filter.")
            params["operationDirections"] = ",".join(
                "BULL" if item == Direction.CALL else "BEAR" for item in directions
            )
        if modes is not None:
            checked_modes = _tokens(modes)
            if any(mode not in _REPORT_MODES for mode in checked_modes):
                raise OrderError("Unsupported operation mode filter.")
            params["binaryOrderTypes"] = ",".join(checked_modes)
        if source not in _REPORT_SOURCES:
            raise OrderError("Unsupported operation source filter.")
        params["source"] = source
        return params

    async def _request_scoped(self, path: str, *, params: dict[str, str] | None = None) -> Any:
        scope = self._history_scope()
        try:
            document = await self._context.http.request(
                "GET",
                path,
                params=params,
                headers=scope[3],
            )
        except AuthError:
            if self._context.generation == scope[0] and id(self._context.session) == scope[1]:
                invalidate_auth(self._context)
                await self._context.clear_persisted_auth()
            raise
        self._assert_history_scope(scope)
        return document

    async def report(
        self,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        symbols: tuple[str, ...] | None = None,
        statuses: tuple[str, ...] | None = None,
        directions: tuple[Direction, ...] | None = None,
        modes: tuple[str, ...] | None = None,
        source: Literal["ALL", "MANUAL", "GPTRADER"] = "ALL",
        sort_by: str = "createdAt",
        sort_mode: Literal["ASC", "DESC"] = "DESC",
        page: int = 0,
        page_size: int = 100,
    ) -> ReportPage:
        if isinstance(page, bool) or not isinstance(page, int) or not 0 <= page <= 100_000:
            raise OrderError("Report page index is invalid.")
        _bound(page_size, 100_000)
        if sort_by not in _REPORT_SORT_FIELDS or sort_mode not in {"ASC", "DESC"}:
            raise OrderError("Unsupported report sort specification.")
        params = self._report_params(
            date_from=date_from,
            date_to=date_to,
            symbols=symbols,
            statuses=statuses,
            directions=directions,
            modes=modes,
            source=source,
        )
        params.update(
            {
                "sortAttributeName": sort_by,
                "sortMode": sort_mode,
                "page": str(page),
                "size": str(page_size),
            }
        )
        document = await self._request_scoped("/report/operations", params=params)
        return parse_operations_report(document)

    async def filters(self) -> Filters:
        document = await self._request_scoped("/report/operationFilters")
        return parse_operation_filters(document)

    async def _resolve_report_params(
        self,
        *,
        date_from: date | None,
        date_to: date | None,
        symbols: tuple[str, ...] | None,
        statuses: tuple[str, ...] | None,
        directions: tuple[Direction, ...] | None,
        modes: tuple[str, ...] | None,
        source: str,
    ) -> dict[str, str]:
        params = self._report_params(
            date_from=date_from,
            date_to=date_to,
            symbols=symbols,
            statuses=HISTORY_STATUSES if statuses is None else statuses,
            directions=(Direction.CALL, Direction.PUT) if directions is None else directions,
            modes=modes,
            source=source,
        )
        scope = self._history_scope()
        if symbols is None:
            assets = await self._execution.market.assets(mode=None)
            self._assert_history_scope(scope)
            resolved = tuple(asset.symbol for asset in assets)
            if not resolved:
                raise OrderError("No symbols available in current inventory for order report.")
            params["symbols"] = ",".join(resolved)
        return params

    async def stats(
        self,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        symbols: tuple[str, ...] | None = None,
        statuses: tuple[str, ...] | None = None,
        directions: tuple[Direction, ...] | None = None,
        modes: tuple[str, ...] | None = None,
        source: Literal["ALL", "MANUAL", "GPTRADER"] = "ALL",
    ) -> Stats:
        params = await self._resolve_report_params(
            date_from=date_from,
            date_to=date_to,
            symbols=symbols,
            statuses=statuses,
            directions=directions,
            modes=modes,
            source=source,
        )
        document = await self._request_scoped("/report/operationsStatistics", params=params)
        return parse_operations_statistics(document)

    async def revenue(
        self,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        symbols: tuple[str, ...] | None = None,
        statuses: tuple[str, ...] | None = None,
        directions: tuple[Direction, ...] | None = None,
        modes: tuple[str, ...] | None = None,
        source: Literal["ALL", "MANUAL", "GPTRADER"] = "ALL",
    ) -> tuple[RevenuePoint, ...]:
        params = await self._resolve_report_params(
            date_from=date_from,
            date_to=date_to,
            symbols=symbols,
            statuses=statuses,
            directions=directions,
            modes=modes,
            source=source,
        )
        document = await self._request_scoped("/report/operationsRevenue", params=params)
        return parse_operations_revenue(document)

    async def composition(
        self,
        order_id: str,
        *,
        before: int = 20,
        after: int = 20,
    ) -> tuple[CandleSlice, ...]:
        if not isinstance(order_id, str) or _ORDER_ID_PATH.fullmatch(order_id) is None:
            raise OrderError("Invalid order identifier for candles composition.")
        if (
            isinstance(before, bool)
            or not isinstance(before, int)
            or not 0 <= before <= 100
            or isinstance(after, bool)
            or not isinstance(after, int)
            or not 0 <= after <= 100
        ):
            raise OrderError("Candles composition bounds are invalid.")
        document = await self._request_scoped(
            f"/orders/{order_id}/candlesComposition",
            params={"beforeCandlesCount": str(before), "afterCandlesCount": str(after)},
        )
        return parse_candles_composition(document)
