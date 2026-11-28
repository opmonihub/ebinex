"""Dynamic inventory and native OPTION candles with explicit data gaps."""

import asyncio
import json
import re
from asyncio import sleep
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from ebinex_sdk._context import ClientContext
from ebinex_sdk.config import Config
from ebinex_sdk.exceptions import (
    AuthError,
    FeatureNotImplementedError,
    MarketError,
    TransportError,
)
from ebinex_sdk.models import Asset, AssetMode, Candle, Environment, MarketEvent
from ebinex_sdk.models.readiness import ConnState
from ebinex_sdk.models.surface import (
    AccountSurface,
    AssetSurface,
    ModeSurface,
    Surface,
    TimeframeSurface,
)
from ebinex_sdk.services._accounts import invalidate_auth
from ebinex_sdk.services._base import Service
from ebinex_sdk.services.accounts import AccountService

_MODES = frozenset({"OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME"})
_TIMEFRAME = re.compile(r"[SMHDW][1-9][0-9]*\Z")
_Scope = tuple[int, str, int]
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_TRADE_CANDLE_SECONDS = {"M1": 60, "M5": 300, "M15": 900}
_CANDLE_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "D1": 86400,
}
_MAX_CANDLE_LIMIT = 2000


class CandleGapError(TransportError):
    """Observed gaps in history or streaming, with actual candles and missing ranges."""

    def __init__(
        self,
        candles: tuple[Candle, ...],
        gaps: tuple[tuple[datetime, datetime], ...],
    ) -> None:
        self.candles = candles
        self.gaps = gaps
        super().__init__("Candle series contains gaps; completeness is unverified.")


def _epoch_milliseconds(value: datetime) -> int:
    if value.tzinfo is None or value.utcoffset() is None or value.microsecond % 1000:
        raise ValueError("Candle range requires timezone and millisecond precision")
    elapsed = value.astimezone(UTC) - _EPOCH
    return elapsed.days * 86_400_000 + elapsed.seconds * 1000 + elapsed.microseconds // 1000


def _candle_decimal(value: Any, *, volume: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, str | int | float | Decimal):
        raise ValueError("Invalid candle number")
    result = Decimal(str(value))
    if not result.is_finite() or (result < 0 if volume else result <= 0):
        raise ValueError("Invalid candle number")
    return result


def _parse_candles(
    document: Any,
    *,
    symbol: str,
    start_ms: int,
    end_ms: int,
    limit: int,
    timeframe: str = "M1",
) -> tuple[Candle, ...]:
    if not isinstance(document, list) or len(document) > limit:
        raise ValueError("Invalid candle response envelope or size")
    candles: list[Candle] = []
    timestamps: set[int] = set()
    for item in document:
        if not isinstance(item, dict):
            raise ValueError("Invalid candle record")
        timestamp = item.get("t")
        if (
            type(timestamp) is not int
            or not start_ms <= timestamp <= end_ms
            or timestamp % (_CANDLE_SECONDS[timeframe] * 1000)
            or timestamp in timestamps
        ):
            raise ValueError("Invalid candle timestamp")
        timestamps.add(timestamp)
        opened = _candle_decimal(item.get("o"))
        high = _candle_decimal(item.get("h"))
        low = _candle_decimal(item.get("l"))
        closed = _candle_decimal(item.get("c"))
        if high < max(opened, closed) or low > min(opened, closed) or low > high:
            raise ValueError("Inconsistent candle OHLC")
        candles.append(
            Candle(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=_EPOCH + timedelta(milliseconds=timestamp),
                open=opened,
                high=high,
                low=low,
                close=closed,
                volume=_candle_decimal(item.get("v"), volume=True),
            )
        )
    return tuple(sorted(candles, key=lambda candle: candle.timestamp))


def _candle_gaps(candles: tuple[Candle, ...]) -> tuple[tuple[datetime, datetime], ...]:
    if not candles:
        return ()
    interval = timedelta(seconds=_CANDLE_SECONDS[candles[0].timeframe])
    return tuple(
        (before.timestamp + interval, after.timestamp - interval)
        for before, after in zip(candles, candles[1:], strict=False)
        if after.timestamp - before.timestamp > interval
    )


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid inventory text")
    return value


def _money(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (Decimal, str, int, float)):
        raise ValueError("Invalid inventory amount")
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError("Invalid inventory amount")
    return result


def _parse_inventory(document: Any) -> tuple[Asset, ...]:
    if not isinstance(document, list):
        raise ValueError("Invalid inventory document")
    assets: list[Asset] = []
    seen: set[str] = set()
    for entry in document:
        if not isinstance(entry, Mapping):
            raise ValueError("Invalid asset entry")
        symbol = _text(entry.get("symbol"))
        if symbol in seen:
            raise ValueError("Duplicate inventory symbol")
        seen.add(symbol)
        market_status = entry.get("marketStatus")
        if market_status not in ("OPEN", "CLOSED"):
            raise ValueError("Unknown market status")
        configurations = entry.get("configModes")
        if not isinstance(configurations, Mapping):
            raise ValueError("Invalid asset configuration")
        modes: dict[str, AssetMode] = {}
        for name, configuration in configurations.items():
            if name not in _MODES or not isinstance(configuration, Mapping):
                raise ValueError("Unknown operation configuration")
            status = configuration.get("status")
            if status not in ("ACTIVE", "INACTIVE"):
                raise ValueError("Unknown operation status")
            frames = configuration.get("candleTimeFrames")
            if (
                not isinstance(frames, list)
                or any(
                    not isinstance(frame, str) or _TIMEFRAME.fullmatch(frame) is None
                    for frame in frames
                )
                or len(frames) != len(set(frames))
            ):
                raise ValueError("Invalid operation timeframes")
            doji = configuration.get("dojiResult")
            if doji is not None and doji not in ("LOSS", "REFUND"):
                raise ValueError("Unknown doji result")
            order_type = configuration.get("orderType")
            if order_type is not None:
                order_type = _text(order_type)
            display_order = configuration.get("displayOrder")
            if display_order is not None and (
                isinstance(display_order, bool) or not isinstance(display_order, int)
            ):
                raise ValueError("Invalid display order")
            modes[name] = AssetMode(
                status=status,
                timeframes=tuple(frames),
                payout=_money(configuration.get("payout")),
                order_type=order_type,
                doji_result=doji,
                display_order=display_order,
            )
        symbol_type = entry.get("symbolType")
        if symbol_type is not None:
            symbol_type = _text(symbol_type)
        assets.append(
            Asset(
                symbol=symbol,
                label=_text(entry.get("symbolLabel", symbol)),
                market_status=market_status,
                symbol_type=symbol_type,
                modes=modes,
                payout=_money(entry.get("payout")),
            )
        )
    return tuple(assets)


class MarketService(Service):
    def __init__(self, config: Config, *, context: ClientContext | None = None) -> None:
        super().__init__(config, context=context)
        self._cache: tuple[Asset, ...] | None = None
        self._cache_scope: _Scope | None = None
        self._expires_at = 0.0
        self._inventory_lock = asyncio.Lock()
        self._refresh_task: asyncio.Task[None] | None = None
        self._refresh_stopped = False

    async def surface(self) -> Surface:
        """Return account aliases and dynamic configuration in one scoped snapshot."""
        scope, _ = self._scope()
        accounts = await AccountService(self._config, context=self._context).list()
        assets = await self._inventory()
        if self._scope()[0] != scope:
            raise TransportError("Operation surface belongs to an obsolete context.")
        counters: dict[Environment, int] = {}
        projected_accounts: list[AccountSurface] = []
        for account in accounts:
            counters[account.environment] = counters.get(account.environment, 0) + 1
            projected_accounts.append(
                AccountSurface(
                    alias=f"account-{account.environment.value.lower()}-{counters[account.environment]}",
                    environment=account.environment,
                    execution_selectable=account.environment == Environment.TEST,
                    selected=account == self._context.account,
                )
            )
        projected_assets: list[AssetSurface] = []
        for asset in assets:
            modes: list[ModeSurface] = []
            for name, mode in asset.modes.items():
                active = asset.market_status == "OPEN" and mode.status == "ACTIVE"
                modes.append(
                    ModeSurface(
                        mode=name,
                        status=mode.status,  # type: ignore[arg-type]
                        timeframes=tuple(
                            TimeframeSurface(
                                timeframe=frame,
                                query_supported=active
                                and name == "OPTION"
                                and frame in _TRADE_CANDLE_SECONDS,
                                stream_supported=active
                                and name == "OPTION"
                                and frame in _TRADE_CANDLE_SECONDS,
                                execution_supported=active
                                and name == "OPTION"
                                and frame in _TRADE_CANDLE_SECONDS,
                            )
                            for frame in mode.timeframes
                        ),
                    )
                )
            projected_assets.append(
                AssetSurface(
                    symbol=asset.symbol,
                    market_status=asset.market_status,  # type: ignore[arg-type]
                    modes=tuple(modes),
                )
            )
        now = self._context.clock.utcnow()
        return Surface(
            generation=scope[0],
            observed_at=now,
            expires_at=now
            + timedelta(seconds=max(0, self._expires_at - self._context.clock.monotonic())),
            sources=("/users/listAccounts", "/orders/availableSymbols"),
            accounts=tuple(projected_accounts),
            assets=tuple(projected_assets),
            orders_ready=self._context.readiness.orders_ready,
        )

    def _scope(self) -> tuple[_Scope, dict[str, str]]:
        context = self._context
        if context.state == ConnState.CLOSED:
            raise TransportError("Market context is closed.")
        session = context.session
        if session is None or (
            session.expires_at is not None and session.expires_at <= context.clock.utcnow()
        ):
            raise AuthError("A valid session is required for market inventory.")
        account = context.account
        if account is None or account.environment != Environment.TEST:
            raise AuthError("A confirmed TEST account is required for market inventory.")
        return (context.generation, account.id, id(session)), {
            "Authorization": f"Bearer {session.access_token.get_secret_value()}",
            "accountId": account.id,
        }

    async def _inventory(self, *, force: bool = False) -> tuple[Asset, ...]:
        scope, _ = self._scope()
        # A background refresh must not put a valid warm read behind network I/O.
        if (
            not force
            and self._cache is not None
            and self._cache_scope == scope
            and self._context.clock.monotonic() < self._expires_at
        ):
            return self._cache
        async with self._inventory_lock:
            scope, headers = self._scope()
            if (
                not force
                and self._cache is not None
                and self._cache_scope == scope
                and self._context.clock.monotonic() < self._expires_at
            ):
                return self._cache
            if self._cache_scope != scope or self._context.clock.monotonic() >= self._expires_at:
                self._cache = None
                self._cache_scope = None
            try:
                document = await self._context.http.request(
                    "GET",
                    "/orders/availableSymbols",
                    headers=headers,
                )
            except AuthError:
                if self._context.generation == scope[0] and id(self._context.session) == scope[2]:
                    self._cache = None
                    self._cache_scope = None
                    invalidate_auth(self._context)
                    await self._context.clear_persisted_auth()
                raise
            error: TransportError | None = None
            assets: tuple[Asset, ...] = ()
            try:
                assets = _parse_inventory(document)
            except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
                error = TransportError(
                    "The asset inventory has an unsupported or invalid configuration."
                )
            if error is not None:
                raise error
            if self._scope()[0] != scope:
                raise TransportError("Market context changed during inventory refresh.")
            self._cache = assets
            self._cache_scope = scope
            self._expires_at = self._context.clock.monotonic() + self._config.asset_cache_ttl
            return assets

    def _start_refresh(self) -> None:
        if not self._refresh_stopped and (self._refresh_task is None or self._refresh_task.done()):
            self._refresh_task = asyncio.create_task(self._refresh_loop())

    async def _refresh_loop(self) -> None:
        while True:
            await sleep(max(self._config.asset_cache_ttl / 2, 0.1))
            try:
                await self._inventory(force=True)
            except AuthError:
                self._cache = None
                self._cache_scope = None
                return
            except TransportError:
                self._cache = None
                self._cache_scope = None
                if self._context.state == ConnState.CLOSED:
                    return

    async def _stop_refresh(self) -> None:
        self._refresh_stopped = True
        task, self._refresh_task = self._refresh_task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._cache = None
        self._cache_scope = None

    async def assets(
        self,
        *,
        mode: str | None = "OPTION",
        timeframe: str | None = None,
    ) -> tuple[Asset, ...]:
        if mode is not None and mode not in _MODES:
            raise TransportError("Unsupported asset operation mode.")
        if timeframe is not None and (mode is None or _TIMEFRAME.fullmatch(timeframe) is None):
            raise TransportError("Invalid asset timeframe filter.")
        assets = await self._inventory()
        self._start_refresh()
        if mode is None:
            return assets
        return tuple(
            asset
            for asset in assets
            if asset.market_status == "OPEN"
            and mode in asset.modes
            and asset.modes[mode].status == "ACTIVE"
            and (timeframe is None or timeframe in asset.modes[mode].timeframes)
        )

    async def asset(self, symbol: str) -> Asset:
        assets = await self._inventory()
        self._start_refresh()
        for asset in assets:
            if asset.symbol == symbol:
                return asset
        raise TransportError("Asset symbol was not found in the current inventory.")

    async def timeframes(self, symbol: str, *, mode: str = "OPTION") -> tuple[str, ...]:
        if mode not in _MODES:
            raise TransportError("Unsupported asset operation mode.")
        asset = await self.asset(symbol)
        configuration = asset.modes.get(mode)
        if (
            asset.market_status != "OPEN"
            or configuration is None
            or configuration.status != "ACTIVE"
        ):
            raise MarketError("The requested asset mode is not active.")
        return configuration.timeframes

    async def candles(
        self,
        symbol: str,
        timeframe: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
        mode: str = "OPTION",
    ) -> tuple[Candle, ...]:
        if not isinstance(timeframe, str) or timeframe not in _CANDLE_SECONDS or mode != "OPTION":
            raise MarketError("The requested candle mode/timeframe is not verified.")
        error: TransportError | None = None
        start_ms = end_ms = 0
        try:
            symbol = _text(symbol)
            if type(limit) is not int or not 1 <= limit <= _MAX_CANDLE_LIMIT:
                raise ValueError("Unsupported candle request")
            if end is None:
                now = (
                    self._context.realtime.broker_clock.now()
                    if self._context.realtime.broker_clock.ready
                    else self._context.clock.utcnow()
                )
                end_dt = now.astimezone(UTC).replace(microsecond=(now.microsecond // 1000) * 1000)
            else:
                end_dt = end
            end_ms = _epoch_milliseconds(end_dt)
            if start is None:
                interval_ms = _CANDLE_SECONDS[timeframe] * 1000
                end_bucket_ms = (end_ms // interval_ms) * interval_ms
                if end_ms > end_bucket_ms and limit > 1:
                    start_ms = end_bucket_ms - (limit - 1) * interval_ms
                else:
                    start_ms = end_bucket_ms - limit * interval_ms
            else:
                start_ms = _epoch_milliseconds(start)
            if start_ms >= end_ms:
                raise ValueError("Invalid candle range")
        except (ValueError, TypeError, OverflowError, AttributeError):
            error = TransportError("Invalid candle request parameters.")
        if error is not None:
            raise error
        scope, headers = self._scope()
        if timeframe in {"M5", "M15"}:
            if timeframe not in await self.timeframes(symbol, mode=mode):
                raise MarketError("The requested timeframe is not active for this asset.")
        elif timeframe in {"M30", "H1", "D1"}:
            await self.asset(symbol)
        if self._scope()[0] != scope:
            raise TransportError("Market context changed during timeframe validation.")
        try:
            document = await self._context.http.request(
                "GET",
                "/dataProvider/aggregatedTrades",
                headers=headers,
                params={
                    "symbol": symbol,
                    "candleTimeFrame": timeframe,
                    "from": str(start_ms),
                    "to": str(end_ms),
                    "limit": str(limit),
                },
            )
        except AuthError:
            if self._context.generation == scope[0] and id(self._context.session) == scope[2]:
                invalidate_auth(self._context)
                await self._context.clear_persisted_auth()
            raise
        if self._scope()[0] != scope:
            raise TransportError("Market context changed during candle retrieval.")
        candles: tuple[Candle, ...] = ()
        try:
            candles = _parse_candles(
                document,
                symbol=symbol,
                start_ms=start_ms,
                end_ms=end_ms,
                limit=limit,
                timeframe=timeframe,
            )
        except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
            error = TransportError("Invalid candle response envelope or values.")
        if error is not None:
            raise error
        gaps = _candle_gaps(candles)
        if gaps:
            raise CandleGapError(candles, gaps)
        return candles

    def stream(self, symbol: str, timeframe: str, *, mode: str = "OPTION") -> AsyncIterator[Candle]:
        if (
            not isinstance(timeframe, str)
            or timeframe not in _TRADE_CANDLE_SECONDS
            or mode != "OPTION"
        ):
            raise MarketError("The requested candle mode/timeframe is not verified.")
        if not isinstance(symbol, str) or re.fullmatch(r"[A-Za-z0-9_-]+", symbol) is None:
            raise TransportError("Invalid candle stream parameters.")
        return self._stream_candles(symbol, timeframe)

    async def _stream_candles(self, symbol: str, timeframe: str) -> AsyncIterator[Candle]:
        scope, _ = self._scope()
        if timeframe != "M1" and timeframe not in await self.timeframes(symbol):
            raise MarketError("The requested timeframe is not active for this asset.")
        if self._scope()[0] != scope:
            raise TransportError("Market context changed during timeframe validation.")
        events = self._context.realtime.listen_market(f"/topic/graph:{symbol}:{timeframe}")
        previous: Candle | None = None
        try:
            async for event in events:
                if self._scope()[0] != scope or event.generation != scope[0]:
                    raise TransportError("Market context changed; candle stream has a gap.")
                error: TransportError | None = None
                candle: Candle | None = None
                try:
                    document = json.loads(event.body, parse_float=Decimal)
                    data = document.get("data") if isinstance(document, dict) else None
                    if not isinstance(data, dict):
                        raise ValueError("Invalid graph envelope")
                    if data.get("event") != "trade":
                        continue
                    if (
                        data.get("symbol", symbol) != symbol
                        or data.get("candleTimeFrame", timeframe) != timeframe
                    ):
                        raise ValueError("Mismatched graph context")
                    payload = data.get("payload")
                    timestamp = payload.get("t") if isinstance(payload, dict) else None
                    if type(timestamp) is not int:
                        raise ValueError("Invalid graph timestamp")
                    candle = _parse_candles(
                        [payload],
                        symbol=symbol,
                        start_ms=timestamp,
                        end_ms=timestamp,
                        limit=1,
                        timeframe=timeframe,
                    )[0]
                except (
                    ValueError,
                    TypeError,
                    InvalidOperation,
                    ValidationError,
                    OverflowError,
                    RecursionError,
                ):
                    error = TransportError("Invalid trade envelope or candle values.")
                if error is not None:
                    raise error
                assert candle is not None
                if previous is not None:
                    if candle == previous:
                        continue
                    if candle.timestamp < previous.timestamp:
                        raise TransportError(
                            "Out-of-order candle stream; continuity is unverified."
                        )
                    gaps = _candle_gaps((previous, candle))
                    if gaps:
                        raise CandleGapError((previous, candle), gaps)
                previous = candle
                yield candle
        finally:
            await events.aclose()

    def ticker(self, symbol: str) -> AsyncIterator[MarketEvent]:
        raise FeatureNotImplementedError("market.ticker")

    def book(self, symbol: str) -> AsyncIterator[MarketEvent]:
        raise FeatureNotImplementedError("market.book")
