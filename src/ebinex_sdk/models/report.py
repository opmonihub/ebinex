"""Immutable models for Ebinex operation reports, statistics, revenue, and candle composition."""

from decimal import Decimal

from pydantic import AwareDatetime, Field

from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.enums import Direction


class ReportRow(SDKModel):
    """Single row from GET /report/operations.

    Note: ``result`` preserves Ebinex's non-negative wire magnitude for both WIN and LOSE.
    """

    order_id: str = Field(repr=False)
    symbol: str
    timeframe: str
    direction: Direction
    status: str
    investment: Decimal
    refund: Decimal | None = None
    accept: Decimal | None = None
    result: Decimal | None = None
    opening_price: Decimal | None = None
    closing_price: Decimal | None = None
    candle_start_at: AwareDatetime | None = None
    created_at: AwareDatetime | None = None
    source: str | None = None


class ReportPage(SDKModel):
    items: tuple[ReportRow, ...]
    page: int = Field(ge=0)
    page_size: int = Field(ge=0)
    number_of_elements: int = Field(ge=0)
    total_elements: int = Field(ge=0)
    total_pages: int = Field(ge=0)


class FilterOption(SDKModel):
    label: str
    value: str


class Filters(SDKModel):
    directions: tuple[FilterOption, ...]
    modes: tuple[FilterOption, ...]
    statuses: tuple[FilterOption, ...]
    symbols: tuple[FilterOption, ...]


class Stats(SDKModel):
    operations_count: int = Field(ge=0)
    revenue: Decimal
    assertivity: Decimal
    total_deposits: Decimal
    total_withdrawals: Decimal


class RevenuePoint(SDKModel):
    date: str
    value: Decimal
    accumulated: Decimal


class CandleSlice(SDKModel):
    current_order_candle: bool
    timestamp: AwareDatetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
