"""Dynamic inventory and native M1 historical/live candles with explicit data gaps."""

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
from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import AuthenticationError, FeatureNotImplementedError, TransportError
from ebinex_sdk.models import AccountEnvironment, Asset, AssetMode, Candle, MarketEvent
from ebinex_sdk.models.readiness import ConnectionState
from ebinex_sdk.services._accounts import invalidate_auth
from ebinex_sdk.services._base import Service

_MODES = frozenset({"OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME"})
_TIMEFRAME = re.compile(r"[SMHDW][1-9][0-9]*\Z")
_Scope = tuple[int, str, int]
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MINUTE = timedelta(minutes=1)


class CandleGapError(TransportError):
    """Observed M1 gaps in history or streaming, with actual candles and missing ranges."""

    def __init__(
        self,
        candles: tuple[Candle, ...],
        gaps: tuple[tuple[datetime, datetime], ...],
    ) -> None:
        self.candles = candles
        self.gaps = gaps
        super().__init__("Candle series contains M1 gaps; completeness is unverified.")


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
    document: Any, *, symbol: str, start_ms: int, end_ms: int, limit: int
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
            or timestamp % 60_000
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
                timeframe="M1",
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
    return tuple(
        (before.timestamp + _MINUTE, after.timestamp - _MINUTE)
        for before, after in zip(candles, candles[1:], strict=False)
        if after.timestamp - before.timestamp > _MINUTE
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
    def __init__(self, config: ClientConfig, *, context: ClientContext | None = None) -> None:
        super().__init__(config, context=context)
        self._cache: tuple[Asset, ...] | None = None
        self._cache_scope: _Scope | None = None
        self._expires_at = 0.0
        self._inventory_lock = asyncio.Lock()
        self._refresh_task: asyncio.Task[None] | None = None
        self._refresh_stopped = False

    def _scope(self) -> tuple[_Scope, dict[str, str]]:
        context = self._context
        if context.state == ConnectionState.CLOSED:
            raise TransportError("Market context is closed.")
        session = context.session
        if session is None or (
            session.expires_at is not None and session.expires_at <= context.clock.utcnow()
        ):
            raise AuthenticationError("A valid session is required for market inventory.")
        account = context.account
        if account is None or account.environment != AccountEnvironment.TEST:
            raise AuthenticationError("A confirmed TEST account is required for market inventory.")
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
            except AuthenticationError:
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
            except AuthenticationError:
                self._cache = None
                self._cache_scope = None
                return
            except TransportError:
                self._cache = None
                self._cache_scope = None
                if self._context.state == ConnectionState.CLOSED:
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

    async def list_assets(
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

    async def get_asset(self, symbol: str) -> Asset:
        assets = await self._inventory()
        self._start_refresh()
        for asset in assets:
            if asset.symbol == symbol:
                return asset
        raise TransportError("Asset symbol was not found in the current inventory.")

    async def get_timeframes(self, symbol: str, *, mode: str = "OPTION") -> tuple[str, ...]:
        if mode not in _MODES:
            raise TransportError("Unsupported asset operation mode.")
        asset = await self.get_asset(symbol)
        configuration = asset.modes.get(mode)
        if (
            asset.market_status != "OPEN"
            or configuration is None
            or configuration.status != "ACTIVE"
        ):
            return ()
        return configuration.timeframes

    async def get_candles(
        self, symbol: str, timeframe: str, *, start: datetime, end: datetime, limit: int = 500
    ) -> tuple[Candle, ...]:
        error: TransportError | None = None
        start_ms = end_ms = 0
        try:
            symbol = _text(symbol)
            if timeframe != "M1" or type(limit) is not int or not 1 <= limit <= 500:
                raise ValueError("Unsupported candle request")
            start_ms, end_ms = _epoch_milliseconds(start), _epoch_milliseconds(end)
            if start_ms >= end_ms:
                raise ValueError("Invalid candle range")
        except (ValueError, TypeError, OverflowError, AttributeError):
            error = TransportError("Invalid M1 candle request parameters.")
        if error is not None:
            raise error
        scope, headers = self._scope()
        try:
            document = await self._context.http.request(
                "GET",
                "/dataProvider/aggregatedTrades",
                headers=headers,
                params={
                    "symbol": symbol,
                    "candleTimeFrame": "M1",
                    "from": str(start_ms),
                    "to": str(end_ms),
                    "limit": str(limit),
                },
            )
        except AuthenticationError:
            if self._context.generation == scope[0] and id(self._context.session) == scope[2]:
                invalidate_auth(self._context)
                await self._context.clear_persisted_auth()
            raise
        if self._scope()[0] != scope:
            raise TransportError("Market context changed during candle retrieval.")
        candles: tuple[Candle, ...] = ()
        try:
            candles = _parse_candles(
                document, symbol=symbol, start_ms=start_ms, end_ms=end_ms, limit=limit
            )
        except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
            error = TransportError("Invalid M1 candle response envelope or values.")
        if error is not None:
            raise error
        gaps = _candle_gaps(candles)
        if gaps:
            raise CandleGapError(candles, gaps)
        return candles

    def stream_candles(self, symbol: str, timeframe: str) -> AsyncIterator[Candle]:
        if (
            not isinstance(symbol, str)
            or re.fullmatch(r"[A-Za-z0-9_-]+", symbol) is None
            or timeframe != "M1"
        ):
            raise TransportError("Invalid M1 candle stream parameters.")
        return self._stream_candles(symbol)

    async def _stream_candles(self, symbol: str) -> AsyncIterator[Candle]:
        scope, _ = self._scope()
        events = self._context.realtime.listen_market(f"/topic/graph:{symbol}:M1")
        previous: Candle | None = None
        try:
            async for event in events:
                if self._scope()[0] != scope or event.generation != scope[0]:
                    raise TransportError("Market context changed; M1 stream has a gap.")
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
                        or data.get("candleTimeFrame", "M1") != "M1"
                    ):
                        raise ValueError("Mismatched graph context")
                    payload = data.get("payload")
                    timestamp = payload.get("t") if isinstance(payload, dict) else None
                    if type(timestamp) is not int:
                        raise ValueError("Invalid graph timestamp")
                    candle = _parse_candles(
                        [payload], symbol=symbol, start_ms=timestamp, end_ms=timestamp, limit=1
                    )[0]
                except (
                    ValueError,
                    TypeError,
                    InvalidOperation,
                    ValidationError,
                    OverflowError,
                    RecursionError,
                ):
                    error = TransportError("Invalid M1 trade envelope or candle values.")
                if error is not None:
                    raise error
                assert candle is not None
                if previous is not None:
                    if candle == previous:
                        continue
                    if candle.timestamp < previous.timestamp:
                        raise TransportError("Out-of-order M1 stream; continuity is unverified.")
                    gaps = _candle_gaps((previous, candle))
                    if gaps:
                        raise CandleGapError((previous, candle), gaps)
                previous = candle
                yield candle
        finally:
            await events.aclose()

    def stream_ticker(self, symbol: str) -> AsyncIterator[MarketEvent]:
        raise FeatureNotImplementedError("market.stream_ticker")

    def stream_order_book(self, symbol: str) -> AsyncIterator[MarketEvent]:
        raise FeatureNotImplementedError("market.stream_order_book")
