"""Native TEST OPTION event projection and wire payload builder (M1/M5/M15)."""

import json
import math
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from ebinex_sdk.exceptions import (
    OrderError,
    ScheduleMismatchError,
    ScheduleUnverifiedError,
    TransportError,
)
from ebinex_sdk.models import Direction, Order, OrderRequest
from ebinex_sdk.services._history import HISTORY_STATUSES

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_SYMBOL = re.compile(r"[A-Z0-9_-]+\Z")
OPTION_DURATION = {"M1": 60, "M5": 300, "M15": 900}


def validate_option_schedule(order: Order, *, entry_at: datetime, timeframe: str) -> Order:
    """Fail closed while retaining the broker identity of an actually accepted order."""
    if order.accepted_entry_at is None or order.accepted_duration is None:
        raise ScheduleUnverifiedError(order)
    if (
        timeframe not in OPTION_DURATION
        or order.request is None
        or order.request.mode != "OPTION"
        or order.request.timeframe != timeframe
        or order.accepted_entry_at != entry_at
        or order.accepted_duration != OPTION_DURATION[timeframe]
    ):
        raise ScheduleMismatchError(order)
    return order


def _identity(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value.strip() != value
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("Invalid identity")
    return value


def _amount(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, str | int | float | Decimal):
        raise ValueError("Invalid amount")
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Invalid amount")
    return result


def parse_default_asset(document: object) -> str:
    """Read the raw /parameters key/value collection, never the UI's mapped dictionary."""
    if isinstance(document, list) and all(isinstance(row, dict) for row in document):
        matches = [row for row in document if row.get("key") == "DEFAULT_COIN"]
        if len(matches) == 1 and matches[0].get("value") == "USDT":
            return "USDT"
    raise TransportError("The native order wire asset is unconfirmed or unsupported.")


def build_option_payload(
    request: OrderRequest,
    *,
    account_id: str,
    client_order_id: str,
    entry_at: datetime,
    price: Decimal,
    asset: str,
) -> dict[str, Any]:
    """Encode the observed TEST contract; authorization and freshness belong to preflight."""
    error: OrderError | None = None
    payload: dict[str, Any] = {}
    try:
        _identity(account_id)
        _identity(client_order_id)
        if (
            request.mode != "OPTION"
            or request.timeframe not in OPTION_DURATION
            or _SYMBOL.fullmatch(request.symbol) is None
            or not request.investment.is_finite()
            or request.investment <= 0
            or request.investment != request.investment.to_integral_value()
            or request.direction not in (Direction.CALL, Direction.PUT)
            or asset != "USDT"
            or entry_at.tzinfo is None
            or entry_at.utcoffset() is None
            or not isinstance(price, Decimal)
            or not price.is_finite()
            or price <= 0
        ):
            raise ValueError("Unsupported native order contract")
        entry_at = entry_at.astimezone(UTC)
        duration_seconds = OPTION_DURATION[request.timeframe]
        interval_minutes = duration_seconds // 60
        if entry_at.second or entry_at.microsecond or entry_at.minute % interval_minutes != 0:
            raise ValueError("Unaligned order target")
        numeric_price = float(price)
        if not math.isfinite(numeric_price) or Decimal(str(numeric_price)) != price:
            raise ValueError("Price cannot be represented by an exact JSON number")
        elapsed = entry_at + timedelta(seconds=duration_seconds) - _EPOCH
        end_ms = elapsed.days * 86_400_000 + elapsed.seconds * 1000
        payload = {
            "binaryOrderType": "OPTION",
            "accountId": account_id,
            "candleTimeFrame": request.timeframe,
            "symbol": request.symbol,
            "direction": "BULL" if request.direction == Direction.CALL else "BEAR",
            "invest": format(request.investment.quantize(Decimal(1)), "f"),
            "asset": asset,
            "candleEndTime": end_ms,
            "price": numeric_price,
            "clientOrderId": client_order_id,
        }
    except (ValueError, TypeError, InvalidOperation, OverflowError, AttributeError):
        error = OrderError("Invalid or unsupported native TEST OPTION order payload.")
    if error is not None:
        raise error
    return payload


def _timestamp(value: object) -> datetime | None:
    if value is None:
        return None
    if type(value) is int:
        return _EPOCH + timedelta(milliseconds=value)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None and parsed.utcoffset() is not None:
            return parsed.astimezone(UTC)
    raise ValueError("Invalid order timestamp")


def _parse(document: dict[str, Any], account_id: str) -> Order:
    if (
        document.get("accountId") != account_id
        or document.get("environment", "TEST") != "TEST"
        or document.get("binaryOrderType") != "OPTION"
        or document.get("candleTimeFrame") not in OPTION_DURATION
        or document.get("status") not in HISTORY_STATUSES
        or document.get("direction") not in ("BULL", "BEAR")
    ):
        raise ValueError("Unsupported order context")
    symbol = _identity(document.get("symbol"))
    if _SYMBOL.fullmatch(symbol) is None:
        raise ValueError("Invalid order symbol")
    start = _timestamp(document.get("candleStartTime"))
    end = _timestamp(document.get("candleEndTime"))
    duration = None
    if start is not None and end is not None:
        seconds = (end - start).total_seconds()
        if seconds <= 0:
            raise ValueError("Invalid accepted order schedule")
        if seconds.is_integer():
            duration = int(seconds)
    if document.get("price") is not None and _amount(document["price"]) <= 0:
        raise ValueError("Invalid observed order price")
    return Order(
        id=_identity(document.get("id")),
        client_order_id=_identity(document.get("clientOrderId")),
        account_id=account_id,
        status=document["status"],
        request=OrderRequest(
            symbol=symbol,
            direction=Direction.CALL if document["direction"] == "BULL" else Direction.PUT,
            investment=_amount(document.get("invest")),
            timeframe=document["candleTimeFrame"],
            mode="OPTION",
        ),
        profit=_amount(document["profit"]) if document.get("profit") is not None else None,
        accepted_entry_at=start,
        accepted_duration=duration,
    )


def parse_order_event(body: str, *, destination: str, account_id: str) -> Order | None:
    """Project execute ACKs and TEST user-order events; errors are not invented rejections."""
    if destination not in {"/user/topic/execute", "/user/topic/TEST"}:
        return None
    error: TransportError | None = None
    order: Order | None = None
    try:
        _identity(account_id)
        document = json.loads(body, parse_float=Decimal)
        if not isinstance(document, dict):
            raise ValueError("Invalid order event envelope")
        if destination == "/user/topic/TEST":
            data = document.get("data")
            if not isinstance(data, dict):
                raise ValueError("Invalid user event envelope")
            if data.get("event") != "single_user_order":
                return None
            document = data.get("payload")
            if not isinstance(document, dict):
                raise ValueError("Invalid user order envelope")
        elif document.get("event") is not None:
            return None
        order = _parse(document, account_id)
    except (
        ValueError,
        TypeError,
        InvalidOperation,
        ValidationError,
        OverflowError,
        RecursionError,
    ):
        error = TransportError("Invalid native TEST order event envelope, context or values.")
    if error is not None:
        raise error
    return order
