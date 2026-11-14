from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from pydantic import AwareDatetime, Field, field_serializer, field_validator

from ebinex_sdk.models.base import SDKModel


class AssetMode(SDKModel):
    """Configuração de operação de um ativo em uma modalidade."""

    status: str
    timeframes: tuple[str, ...] = ()
    payout: Decimal | None = None
    order_type: str | None = None
    doji_result: str | None = None
    display_order: int | None = None


class Asset(SDKModel):
    symbol: str
    label: str
    market_status: str
    symbol_type: str | None = None
    payout: Decimal | None = None
    modes: Mapping[str, AssetMode] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)

    @field_validator("modes", mode="after")
    @classmethod
    def freeze_modes(cls, value: Mapping[str, AssetMode]) -> Mapping[str, AssetMode]:
        return MappingProxyType(dict(value))

    @field_serializer("modes")
    def serialize_modes(self, value: Mapping[str, AssetMode]) -> dict[str, AssetMode]:
        return dict(value)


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
