"""Pure allowlisted parsers for /report/* and /orders/{id}/candlesComposition."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from ebinex_sdk.exceptions import TransportError
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.models.report import (
    CandleSlice,
    FilterOption,
    Filters,
    ReportPage,
    ReportRow,
    RevenuePoint,
    Stats,
)
from ebinex_sdk.services._history import HISTORY_STATUSES

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _identity(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid report identifier")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid report text")
    return value


def _decimal(value: Any, *, positive: bool = False, non_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("Invalid report decimal")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Non-finite report decimal")
    if positive and amount <= 0:
        raise ValueError("Expected positive report decimal")
    if non_negative and amount < 0:
        raise ValueError("Expected non-negative report decimal")
    return amount


def _optional_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return _decimal(value)


def _non_negative_int(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid report integer")
    return value


def _timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Unsupported report timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Report timestamp has no timezone")
    return parsed.astimezone(UTC)


def _parse_report_page(data: Any) -> ReportPage:
    if not isinstance(data, Mapping):
        raise ValueError("Invalid report envelope")
    raw_rows = data.get("data")
    if not isinstance(raw_rows, list):
        raise ValueError("Invalid report rows")
    rows: list[ReportRow] = []
    for row in raw_rows:
        if not isinstance(row, Mapping):
            raise ValueError("Invalid report row")
        status = row.get("status")
        if not isinstance(status, str) or status not in HISTORY_STATUSES:
            raise ValueError("Unknown report status")
        direction_raw = row.get("orderDirection")
        if direction_raw not in ("BULL", "BEAR"):
            raise ValueError("Unknown report direction")
        source = row.get("source")
        if source is not None:
            source = _identity(source)
        rows.append(
            ReportRow(
                order_id=_identity(row.get("orderId")),
                symbol=_identity(row.get("symbol")),
                timeframe=_identity(row.get("candleTimeFrame")),
                direction=Direction.CALL if direction_raw == "BULL" else Direction.PUT,
                status=status,
                investment=_decimal(row.get("investment")),
                refund=_optional_decimal(row.get("refund")),
                accept=_optional_decimal(row.get("accept")),
                result=_optional_decimal(row.get("result")),
                opening_price=_optional_decimal(row.get("cop")),
                closing_price=_optional_decimal(row.get("ccp")),
                candle_start_at=_timestamp(row.get("candleStartTime")),
                created_at=_timestamp(row.get("createdAt")),
                source=source,
            )
        )
    return ReportPage(
        items=tuple(rows),
        page=_non_negative_int(data.get("page")),
        page_size=_non_negative_int(data.get("pageSize")),
        number_of_elements=_non_negative_int(data.get("numberOfElements")),
        total_elements=_non_negative_int(data.get("totalElements")),
        total_pages=_non_negative_int(data.get("totalPages")),
    )


def parse_operations_report(data: Any) -> ReportPage:
    try:
        return _parse_report_page(data)
    except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
        raise TransportError("Invalid or unsupported operations report response.") from None


def _parse_filter_options(raw: Any) -> tuple[FilterOption, ...]:
    if not isinstance(raw, list):
        raise ValueError("Invalid filter options list")
    options: list[FilterOption] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise ValueError("Invalid filter option")
        options.append(FilterOption(label=_text(item.get("label")), value=_text(item.get("value"))))
    return tuple(options)


def parse_operation_filters(data: Any) -> Filters:
    try:
        if not isinstance(data, Mapping):
            raise ValueError("Invalid operation filters envelope")
        return Filters(
            directions=_parse_filter_options(data.get("operationDirections")),
            modes=_parse_filter_options(data.get("binaryOrderTypes")),
            statuses=_parse_filter_options(data.get("statuses")),
            symbols=_parse_filter_options(data.get("pairs")),
        )
    except (ValueError, TypeError, ValidationError):
        raise TransportError("Invalid or unsupported operation filters response.") from None


def parse_operations_statistics(data: Any) -> Stats:
    try:
        if not isinstance(data, Mapping):
            raise ValueError("Invalid statistics envelope")
        return Stats(
            operations_count=_non_negative_int(data.get("operationsCount")),
            revenue=_decimal(data.get("revenue")),
            assertivity=_decimal(data.get("assertivity")),
            total_deposits=_decimal(data.get("totalDeposits")),
            total_withdrawals=_decimal(data.get("totalWithdrawals")),
        )
    except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
        raise TransportError("Invalid or unsupported operations statistics response.") from None


def parse_operations_revenue(data: Any) -> tuple[RevenuePoint, ...]:
    try:
        if not isinstance(data, Mapping):
            raise ValueError("Invalid revenue envelope")
        raw_points = data.get("revenueByDate")
        if not isinstance(raw_points, list):
            raise ValueError("Invalid revenueByDate list")
        points: list[RevenuePoint] = []
        for item in raw_points:
            if not isinstance(item, Mapping):
                raise ValueError("Invalid revenue point")
            points.append(
                RevenuePoint(
                    date=_identity(item.get("time")),
                    value=_decimal(item.get("value")),
                    accumulated=_decimal(item.get("accumulated")),
                )
            )
        return tuple(points)
    except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
        raise TransportError("Invalid or unsupported operations revenue response.") from None


def parse_candles_composition(data: Any) -> tuple[CandleSlice, ...]:
    try:
        if not isinstance(data, list):
            raise ValueError("Invalid candles composition envelope")
        items: list[CandleSlice] = []
        for entry in data:
            if not isinstance(entry, Mapping):
                raise ValueError("Invalid candles composition entry")
            current = entry.get("currentOrderCandle")
            if not isinstance(current, bool):
                raise ValueError("Invalid currentOrderCandle flag")
            candle = entry.get("candle")
            if not isinstance(candle, Mapping):
                raise ValueError("Invalid composition candle")
            ts = candle.get("t")
            if type(ts) is not int:
                raise ValueError("Invalid composition candle timestamp")
            opened = _decimal(candle.get("o"), positive=True)
            high = _decimal(candle.get("h"), positive=True)
            low = _decimal(candle.get("l"), positive=True)
            closed = _decimal(candle.get("c"), positive=True)
            if high < max(opened, closed) or low > min(opened, closed) or low > high:
                raise ValueError("Inconsistent composition candle OHLC")
            items.append(
                CandleSlice(
                    current_order_candle=current,
                    timestamp=_EPOCH + timedelta(milliseconds=ts),
                    open=opened,
                    high=high,
                    low=low,
                    close=closed,
                    volume=_decimal(candle.get("v"), non_negative=True),
                )
            )
        return tuple(items)
    except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
        raise TransportError("Invalid or unsupported candles composition response.") from None
