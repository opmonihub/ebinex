from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, Field

from ebinex_sdk.models.base import SDKModel


class AssetMode(SDKModel):
    """Configuração de operação de um ativo em uma modalidade."""

    status: str
    timeframes: tuple[str, ...] = ()
    payout: Decimal | None = None
    order_type: str | None = None


class Asset(SDKModel):
    symbol: str
    label: str
    market_status: str
    symbol_type: str | None = None
    modes: dict[str, AssetMode] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)


class Candle(SDKModel):
    symbol: str
    timeframe: str
    timestamp: AwareDatetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


class MarketEvent(SDKModel):
    symbol: str
    event: str
    payload: dict[str, Any] = Field(default_factory=dict)
