from collections.abc import AsyncIterator
from datetime import datetime

from ebinex_sdk.exceptions import FeatureNotImplementedError
from ebinex_sdk.models import Asset, Candle, MarketEvent
from ebinex_sdk.services._base import Service


class MarketService(Service):
    async def list_assets(self, *, mode: str = "OPTION") -> tuple[Asset, ...]:
        raise FeatureNotImplementedError("market.list_assets")

    async def get_asset(self, symbol: str) -> Asset:
        raise FeatureNotImplementedError("market.get_asset")

    async def get_timeframes(self, symbol: str, *, mode: str = "OPTION") -> tuple[str, ...]:
        raise FeatureNotImplementedError("market.get_timeframes")

    async def get_candles(
        self, symbol: str, timeframe: str, *, start: datetime, end: datetime
    ) -> tuple[Candle, ...]:
        raise FeatureNotImplementedError("market.get_candles")

    def stream_candles(self, symbol: str, timeframe: str) -> AsyncIterator[Candle]:
        raise FeatureNotImplementedError("market.stream_candles")

    def stream_ticker(self, symbol: str) -> AsyncIterator[MarketEvent]:
        raise FeatureNotImplementedError("market.stream_ticker")

    def stream_order_book(self, symbol: str) -> AsyncIterator[MarketEvent]:
        raise FeatureNotImplementedError("market.stream_order_book")
