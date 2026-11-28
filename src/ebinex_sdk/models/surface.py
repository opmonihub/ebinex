"""Immutable discovery snapshots; availability never grants order authorization."""

from typing import Literal

from pydantic import AwareDatetime

from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.enums import Environment


class AccountSurface(SDKModel):
    alias: str
    environment: Environment
    execution_selectable: bool
    selected: bool


class TimeframeSurface(SDKModel):
    timeframe: str
    query_supported: bool
    stream_supported: bool
    execution_supported: bool


class ModeSurface(SDKModel):
    mode: str
    status: Literal["ACTIVE", "INACTIVE"]
    timeframes: tuple[TimeframeSurface, ...]


class AssetSurface(SDKModel):
    symbol: str
    market_status: Literal["OPEN", "CLOSED"]
    modes: tuple[ModeSurface, ...]


class Surface(SDKModel):
    environment: Literal[Environment.TEST] = Environment.TEST
    generation: int
    observed_at: AwareDatetime
    expires_at: AwareDatetime
    provenance: Literal["http-response"] = "http-response"
    sources: tuple[str, ...]
    accounts: tuple[AccountSurface, ...]
    assets: tuple[AssetSurface, ...]
    orders_ready: bool
