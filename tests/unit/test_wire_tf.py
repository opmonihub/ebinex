"""Synthetic tests derived from separately documented browser M5/M15 observations."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from ebinex_sdk import Direction, OrderRequest
from ebinex_sdk.exceptions import OrderError, ScheduleMismatchError, TransportError
from ebinex_sdk.services._wire import build_option_payload, parse_order_event


def event(frame: str) -> dict[str, object]:
    start = datetime(2026, 11, 14, 15, 45, tzinfo=UTC)
    return {
        "id": "synthetic-order",
        "clientOrderId": "synthetic-client",
        "accountId": "synthetic-account",
        "environment": "TEST",
        "symbol": "CRXUSDT",
        "binaryOrderType": "OPTION",
        "direction": "BULL",
        "invest": 1,
        "price": 106.7756,
        "candleTimeFrame": frame,
        "status": "PENDING",
        "candleStartTime": start.isoformat(),
        "candleEndTime": (start + timedelta(minutes=int(frame[1:]))).isoformat(),
    }


@pytest.mark.parametrize("frame,seconds", [("M5", 300), ("M15", 900)])
def test_observed_ack_and_epoch_event_preserve_frame_and_schedule(frame: str, seconds: int) -> None:
    body = event(frame)
    ack = parse_order_event(
        json.dumps(body), destination="/user/topic/execute", account_id="synthetic-account"
    )
    assert ack is not None and ack.request is not None
    assert ack.request.timeframe == frame and ack.accepted_duration == seconds
    body["candleStartTime"] = int(
        datetime.fromisoformat(str(body["candleStartTime"])).timestamp() * 1000
    )
    body["candleEndTime"] = int(
        datetime.fromisoformat(str(body["candleEndTime"])).timestamp() * 1000
    )
    body["status"] = "WIN"
    terminal = parse_order_event(
        json.dumps({"data": {"event": "single_user_order", "payload": body}}),
        destination="/user/topic/TEST",
        account_id="synthetic-account",
    )
    assert terminal is not None and terminal.request == ack.request
    assert terminal.status == "WIN" and terminal.accepted_duration == seconds


@pytest.mark.parametrize("frame", ["M5", "M15"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("environment", "REAL"),
        ("accountId", "foreign"),
        ("binaryOrderType", "RETRACTION_DURATION"),
        ("candleTimeFrame", "H1"),
        ("invest", True),
        ("price", "NaN"),
        ("clientOrderId", ""),
    ],
)
def test_expanded_parser_rejects_malformed_or_foreign_context(
    frame: str, field: str, value: object
) -> None:
    with pytest.raises(TransportError):
        parse_order_event(
            json.dumps({**event(frame), field: value}),
            destination="/user/topic/execute",
            account_id="synthetic-account",
        )


@pytest.mark.parametrize("frame", ["M5", "M15"])
def test_schedule_divergence_preserves_accepted_identity_but_fails_closed(frame: str) -> None:
    from ebinex_sdk.services._wire import validate_option_schedule

    body = event(frame)
    order = parse_order_event(
        json.dumps(body), destination="/user/topic/execute", account_id="synthetic-account"
    )
    assert order is not None
    validate_option_schedule(
        order, entry_at=datetime(2026, 11, 14, 15, 45, tzinfo=UTC), timeframe=frame
    )
    with pytest.raises(ScheduleMismatchError) as caught:
        validate_option_schedule(
            order, entry_at=datetime(2026, 11, 14, 16, tzinfo=UTC), timeframe=frame
        )
    assert caught.value.order.id == order.id
    with pytest.raises(ScheduleMismatchError):
        validate_option_schedule(order, entry_at=order.accepted_entry_at, timeframe="M1")


@pytest.mark.parametrize("frame,seconds", [("M5", 300), ("M15", 900)])
def test_m5_and_m15_native_wire_publication_and_alignment(frame: str, seconds: int) -> None:
    request = OrderRequest(
        symbol="CRXUSDT", timeframe=frame, direction=Direction.CALL, investment=Decimal(1)
    )
    payload = build_option_payload(
        request,
        account_id="synthetic-account",
        client_order_id="synthetic-client",
        entry_at=datetime(2026, 11, 14, 15, 45, tzinfo=UTC),
        price=Decimal("106.7756"),
        asset="USDT",
    )
    assert payload["candleTimeFrame"] == frame
    assert payload["candleEndTime"] == int(
        (datetime(2026, 11, 14, 15, 45, tzinfo=UTC) + timedelta(seconds=seconds)).timestamp() * 1000
    )
    with pytest.raises(OrderError):
        build_option_payload(
            request,
            account_id="synthetic-account",
            client_order_id="synthetic-client",
            entry_at=datetime(2026, 11, 14, 15, 46, tzinfo=UTC),
            price=Decimal("106.7756"),
            asset="USDT",
        )
