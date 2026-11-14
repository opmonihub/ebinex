"""Pure allowlisted history parsing; absence is never proof of non-submission."""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from ebinex_sdk.exceptions import TransportError
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.models.order import Order, OrderRequest
from ebinex_sdk.models.reconciliation import (
    HistoricalOrder,
    ReconciliationResult,
    ReconciliationStatus,
)

HISTORY_STATUSES = ("PENDING", "OPEN", "CANCELED", "REFUNDED", "WIN", "LOSE")
TERMINAL_STATUSES = frozenset({"CANCELED", "REFUNDED", "WIN", "LOSE"})
_MODES = frozenset({"OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME"})


def _identity(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid order identity")
    return value


def _amount(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("Invalid order amount")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Invalid order amount")
    return amount


def _timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Unsupported historical timestamp")
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Historical timestamp has no timezone")
    return result.astimezone(UTC)


def _parse(data: Any, account_id: str) -> tuple[HistoricalOrder, ...]:
    if not isinstance(data, list):
        raise ValueError("Invalid historical document")
    orders: list[HistoricalOrder] = []
    for row in data:
        if not isinstance(row, Mapping):
            raise ValueError("Invalid historical row")
        if (
            row.get("accountId", account_id) != account_id
            or row.get("environment", "TEST") != "TEST"
        ):
            raise ValueError("Historical account mismatch")
        status = row.get("status")
        if not isinstance(status, str) or status not in HISTORY_STATUSES:
            raise ValueError("Unknown historical status")
        direction = row.get("direction")
        if direction not in ("BULL", "BEAR"):
            raise ValueError("Unknown historical direction")
        mode = row.get("binaryOrderType")
        if not isinstance(mode, str) or mode not in _MODES:
            raise ValueError("Unknown historical mode")
        client_id = row.get("clientOrderId")
        if client_id is not None:
            client_id = _identity(client_id)
        start, end = _timestamp(row.get("candleStartTime")), _timestamp(row.get("candleEndTime"))
        duration = None
        if start is not None and end is not None:
            seconds = Decimal(str((end - start).total_seconds()))
            if seconds <= 0:
                raise ValueError("Invalid historical schedule")
            if seconds == seconds.to_integral_value():
                duration = int(seconds)
        orders.append(
            HistoricalOrder(
                id=_identity(row.get("id")),
                status=status,
                account_id=account_id,
                request=OrderRequest(
                    symbol=_identity(row.get("symbol")),
                    direction=Direction.CALL if direction == "BULL" else Direction.PUT,
                    investment=_amount(row.get("invest")),
                    timeframe=_identity(row.get("candleTimeFrame")),
                    mode=mode,
                ),
                profit=_amount(row["profit"]) if row.get("profit") is not None else None,
                client_order_id=client_id,
                accepted_entry_at=start,
                accepted_duration=duration,
                broker_created_at=_timestamp(row.get("createdAtBrokerTime")),
                accepted_end_at=end,
            )
        )
    return tuple(orders)


def parse_history(data: Any, *, account_id: str) -> tuple[HistoricalOrder, ...]:
    error: TransportError | None = None
    orders: tuple[HistoricalOrder, ...] = ()
    try:
        orders = _parse(data, account_id)
    except (ValueError, TypeError, InvalidOperation, ValidationError, OverflowError):
        error = TransportError("Invalid or unsupported historical order response.")
    if error is not None:
        raise error
    return orders


def merge_orders(*pages: Iterable[Order]) -> tuple[Order, ...]:
    merged: dict[str, Order] = {}
    for page in pages:
        for order in page:
            previous = merged.get(order.id)
            if previous is None:
                merged[order.id] = order
                continue
            if (
                previous.account_id != order.account_id
                or previous.request != order.request
                or previous.client_order_id != order.client_order_id
                or (
                    previous.accepted_entry_at is not None
                    and order.accepted_entry_at is not None
                    and previous.accepted_entry_at != order.accepted_entry_at
                )
                or (
                    previous.accepted_duration is not None
                    and order.accepted_duration is not None
                    and previous.accepted_duration != order.accepted_duration
                )
            ):
                raise TransportError("Historical order identity has conflicting records.")
            if previous.status in TERMINAL_STATUSES:
                if order.status in TERMINAL_STATUSES and (
                    previous.status != order.status
                    or (
                        previous.profit is not None
                        and order.profit is not None
                        and previous.profit != order.profit
                    )
                ):
                    raise TransportError("Historical order has conflicting terminal outcomes.")
                merged[order.id] = previous.model_copy(
                    update={
                        "accepted_entry_at": previous.accepted_entry_at or order.accepted_entry_at,
                        "accepted_duration": previous.accepted_duration or order.accepted_duration,
                        "profit": previous.profit if previous.profit is not None else order.profit,
                    }
                )
                continue
            if order.status in TERMINAL_STATUSES or (
                previous.status == "PENDING" and order.status == "OPEN"
            ):
                merged[order.id] = order.model_copy(
                    update={
                        "accepted_entry_at": order.accepted_entry_at or previous.accepted_entry_at,
                        "accepted_duration": order.accepted_duration or previous.accepted_duration,
                        "profit": order.profit if order.profit is not None else previous.profit,
                    }
                )
            else:
                merged[order.id] = previous.model_copy(
                    update={
                        "accepted_entry_at": previous.accepted_entry_at or order.accepted_entry_at,
                        "accepted_duration": previous.accepted_duration or order.accepted_duration,
                    }
                )
    return tuple(merged.values())


def classify_reconciliation(
    orders: Iterable[Order],
    *,
    account_id: str,
    broker_order_id: str | None = None,
    client_order_id: str | None = None,
    complete: bool = False,
    pages_examined: int = 0,
) -> ReconciliationResult:
    def result(
        status: ReconciliationStatus, reason: Any, order: Order | None = None
    ) -> ReconciliationResult:
        return ReconciliationResult(
            status=status,
            reason=reason,
            order=order,
            complete=complete,
            pages_examined=pages_examined,
        )

    if broker_order_id is None and client_order_id is None:
        return result(ReconciliationStatus.INCONCLUSIVE, "no_authoritative_match")
    matches: list[Order] = []
    for order in merge_orders(orders):
        broker_match = broker_order_id is not None and order.id == broker_order_id
        client_match = client_order_id is not None and order.client_order_id == client_order_id
        if not broker_match and not client_match:
            continue
        if (
            order.account_id != account_id
            or (broker_order_id is not None and not broker_match)
            or (client_order_id is not None and not client_match)
        ):
            return result(ReconciliationStatus.INCONCLUSIVE, "conflicting_identity")
        matches.append(order)
    if len(matches) > 1:
        return result(ReconciliationStatus.INCONCLUSIVE, "conflicting_identity")
    if not matches:
        return result(ReconciliationStatus.INCONCLUSIVE, "no_authoritative_match")
    return result(ReconciliationStatus.CONFIRMED, "authoritative_match", matches[0])
