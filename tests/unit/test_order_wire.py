"""Offline synthetic wire contracts; native evidence remains in separate reports."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from ebinex_sdk import Account, AccountEnvironment, ClientConfig, OrderRequest, Session
from ebinex_sdk._context import ClientContext
from ebinex_sdk.exceptions import OrderError, TransportError
from ebinex_sdk.models import ConnectionState, Direction, ReadinessSnapshot


def test_native_authorization_requires_explicit_opt_in_current_test_session() -> None:
    assert ClientConfig().enable_test_orders is False
    ctx = ClientContext(ClientConfig(enable_test_orders=True))
    assert not ctx.readiness.authorization_ready
    ctx.session = Session(access_token="synthetic-token")
    ctx.account = Account(id="synthetic-account", environment=AccountEnvironment.TEST)
    assert ctx.readiness.authorization_ready
    assert not ctx.readiness.proof_available
    ctx.session = Session(
        access_token="synthetic-token", expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )
    assert not ctx.readiness.authorization_ready
    ctx.session = Session(access_token="synthetic-token")
    ctx.account = Account(id="synthetic-real", environment=AccountEnvironment.REAL)
    assert not ctx.readiness.authorization_ready
    ctx.account = Account(id="synthetic-account", environment=AccountEnvironment.TEST)
    ctx.state = ConnectionState.CLOSED
    assert not ctx.readiness.authorization_ready
    other = ClientContext(
        ClientConfig(enable_test_orders=True, environment=AccountEnvironment.REAL)
    )
    other.session, other.account = ctx.session, ctx.account
    assert not other.readiness.authorization_ready


def test_empty_token_cannot_supply_native_authorization() -> None:
    ctx = ClientContext(ClientConfig(enable_test_orders=True))
    ctx.session = Session(access_token="")
    ctx.account = Account(id="synthetic-account", environment=AccountEnvironment.TEST)
    assert not ctx.readiness.authorization_ready


@pytest.mark.parametrize("investment", [Decimal("-1"), Decimal("0"), Decimal("NaN")])
def test_wire_revalidates_untrusted_model_copy(investment: Decimal) -> None:
    from ebinex_sdk.services._order_wire import build_option_payload

    request = OrderRequest(
        symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal("1"), timeframe="M1"
    ).model_copy(update={"investment": investment})
    with pytest.raises(OrderError):
        build_option_payload(
            request,
            account_id="synthetic-account",
            client_order_id="synthetic-client",
            entry_at=datetime(2026, 11, 14, 11, 27, tzinfo=UTC),
            price=Decimal("67309.49"),
            asset="USDT",
        )


def test_native_authorization_satisfies_only_the_authorization_readiness_requirement() -> None:
    fields = dict(
        state=ConnectionState.READY,
        authenticated=True,
        test_account_confirmed=True,
        stomp_connected=True,
        heartbeat_ready=True,
        clock_ready=True,
        subscriptions_ready=True,
        handshake_ready=True,
        reconciliation_ready=True,
        journal_available=True,
    )
    assert ReadinessSnapshot(**fields, authorization_ready=True).orders_ready
    assert not ReadinessSnapshot(**fields, authorization_ready=True).proof_available
    assert ReadinessSnapshot(**fields, proof_available=True).orders_ready
    assert ReadinessSnapshot(**fields).reasons == ("proof_unavailable",)
    assert not ReadinessSnapshot(
        **{**fields, "journal_available": False}, authorization_ready=True
    ).orders_ready
    with pytest.raises(ValidationError):
        ClientConfig(enable_test_orders="yes")


def test_parameters_use_raw_key_value_rows_and_observed_wire_asset() -> None:
    from ebinex_sdk.services._order_wire import parse_default_asset

    assert (
        parse_default_asset(
            [{"key": "OTHER", "value": "private-unused"}, {"key": "DEFAULT_COIN", "value": "USDT"}]
        )
        == "USDT"
    )
    for invalid in (
        {"DEFAULT_COIN": {"value": "USDT"}},
        [],
        [{"key": "DEFAULT_COIN", "value": "USD"}],
        [{"key": "default_coin", "value": "USDT"}],
        [{"key": "DEFAULT_COIN", "value": "usdt"}],
        [{"key": "DEFAULT_COIN", "value": "USDT"}] * 2,
    ):
        with pytest.raises(TransportError) as caught:
            parse_default_asset(invalid)
        assert "private-unused" not in str(caught.value)


@pytest.mark.parametrize("direction,wire", [(Direction.CALL, "BULL"), (Direction.PUT, "BEAR")])
def test_payload_preserves_native_types_target_and_omits_browser_proof(
    direction: Direction, wire: str
) -> None:
    from ebinex_sdk.services._order_wire import build_option_payload

    request = OrderRequest(
        symbol="BTCUSDX", direction=direction, investment=Decimal("1.00"), timeframe="M1"
    )
    payload = build_option_payload(
        request,
        account_id="synthetic-account",
        client_order_id="synthetic-client",
        entry_at=datetime(2026, 11, 14, 11, 27, tzinfo=UTC),
        price=Decimal("67309.49"),
        asset="USDT",
    )
    assert payload == {
        "binaryOrderType": "OPTION",
        "accountId": "synthetic-account",
        "candleTimeFrame": "M1",
        "symbol": "BTCUSDX",
        "direction": wire,
        "invest": "1",
        "asset": "USDT",
        "candleEndTime": 1794655680000,
        "price": 67309.49,
        "clientOrderId": "synthetic-client",
    }
    assert "interactionProof" not in payload
    assert isinstance(json.loads(json.dumps(payload, allow_nan=False))["price"], float)


@pytest.mark.parametrize(
    "change",
    [
        {"timeframe": "M5"},
        {"mode": "RETRACTION_DURATION"},
        {"investment": Decimal("1.5")},
        {"symbol": "btcusdx"},
        {"symbol": "BTCUSDX:injected"},
    ],
)
def test_payload_rejects_unverified_execution_contract(change: dict[str, Any]) -> None:
    from ebinex_sdk.services._order_wire import build_option_payload

    request = OrderRequest(
        **{
            "symbol": "BTCUSDX",
            "direction": Direction.CALL,
            "investment": Decimal("1"),
            "timeframe": "M1",
            **change,
        }
    )
    with pytest.raises(OrderError):
        build_option_payload(
            request,
            account_id="synthetic-account",
            client_order_id="synthetic-client",
            entry_at=datetime(2026, 11, 14, 11, 27, tzinfo=UTC),
            price=Decimal("67309.49"),
            asset="USDT",
        )


@pytest.mark.parametrize(
    "change",
    [
        {"entry_at": datetime(2026, 11, 14, 11, 27)},
        {"entry_at": datetime(2026, 11, 14, 11, 27, 1, tzinfo=UTC)},
        {"asset": "USD"},
        {"price": Decimal("NaN")},
        {"price": Decimal("0")},
        {"price": Decimal("1.12345678901234567890123")},
        {"account_id": "\nprivate-canary"},
        {"client_order_id": " "},
    ],
)
def test_payload_rejects_invalid_inputs_without_leaking_values(change: dict[str, Any]) -> None:
    from ebinex_sdk.services._order_wire import build_option_payload

    request = OrderRequest(
        symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal("1"), timeframe="M1"
    )
    with pytest.raises(OrderError) as caught:
        build_option_payload(
            request,
            **{
                "account_id": "synthetic-account",
                "client_order_id": "synthetic-client",
                "entry_at": datetime(2026, 11, 14, 11, 27, tzinfo=UTC),
                "price": Decimal("67309.49"),
                "asset": "USDT",
                **change,
            },
        )
    assert "private-canary" not in str(caught.value)


def record(**values: Any) -> dict[str, Any]:
    return {
        "id": "synthetic-order",
        "clientOrderId": "synthetic-client",
        "accountId": "synthetic-account",
        "environment": "TEST",
        "symbol": "BTCUSDX",
        "binaryOrderType": "OPTION",
        "direction": "BULL",
        "invest": 1,
        "price": 67309.49,
        "candleTimeFrame": "M1",
        "status": "PENDING",
        "candleStartTime": "2026-11-14T11:27:00+00:00",
        "candleEndTime": "2026-11-14T11:28:00+00:00",
        "profit": 0,
        "email": "private-canary",
        "token": "private-canary",
        **values,
    }


def test_order_parser_projects_top_ack_and_nested_test_event_without_raw_data() -> None:
    from ebinex_sdk.services._order_wire import parse_order_event

    ack = parse_order_event(
        json.dumps(record()), destination="/user/topic/execute", account_id="synthetic-account"
    )
    assert ack is not None
    assert (ack.id, ack.client_order_id, ack.status) == (
        "synthetic-order",
        "synthetic-client",
        "PENDING",
    )
    assert ack.request is not None and ack.request.direction == Direction.CALL
    assert ack.request.price is None
    assert ack.accepted_entry_at == datetime(2026, 11, 14, 11, 27, tzinfo=UTC)
    assert ack.accepted_duration == 60
    assert ack.raw == {} and "private-canary" not in ack.model_dump_json()
    nested = {
        "data": {
            "event": "single_user_order",
            "payload": record(
                status="LOSE", candleStartTime=1794655620000, candleEndTime=1794655680000
            ),
        }
    }
    terminal = parse_order_event(
        json.dumps(nested), destination="/user/topic/TEST", account_id="synthetic-account"
    )
    assert terminal is not None and terminal.status == "LOSE" and terminal.accepted_duration == 60


def test_event_price_is_not_part_of_canonical_history_intent() -> None:
    from ebinex_sdk.services._history import merge_orders, parse_history
    from ebinex_sdk.services._order_wire import parse_order_event

    document = record()
    event = parse_order_event(
        json.dumps(document), destination="/user/topic/execute", account_id="synthetic-account"
    )
    history = parse_history([document], account_id="synthetic-account")[0]
    request = OrderRequest(
        symbol="BTCUSDX", direction=Direction.CALL, investment=Decimal("1"), timeframe="M1"
    )
    assert event is not None
    assert event.request == history.request == request
    assert len(merge_orders((event,), (history,))) == 1


@pytest.mark.parametrize(
    "start,end,duration",
    [
        ("2026-11-14T12:00:15+00:00", "2026-11-14T12:01:15+00:00", 60),
        ("2026-11-14T12:00:00+00:00", "2026-11-14T12:02:00+00:00", 120),
        ("2026-11-14T12:00:00.100000+00:00", "2026-11-14T12:00:00.600000+00:00", None),
    ],
)
def test_accepted_schedule_is_preserved_for_execution_mismatch_diagnosis(
    start: str, end: str, duration: int | None
) -> None:
    from ebinex_sdk.services._order_wire import parse_order_event

    order = parse_order_event(
        json.dumps(record(candleStartTime=start, candleEndTime=end)),
        destination="/user/topic/execute",
        account_id="synthetic-account",
    )
    assert order is not None
    assert order.id == "synthetic-order"
    assert order.accepted_entry_at == datetime.fromisoformat(start)
    assert order.accepted_duration == duration


@pytest.mark.parametrize(
    "change",
    [
        {"accountId": "private-canary"},
        {"environment": "REAL"},
        {"status": "UNKNOWN"},
        {"direction": "bull"},
        {"invest": True},
        {"profit": "NaN"},
        {"price": "Infinity"},
        {"candleTimeFrame": "H1"},
        {"candleStartTime": "2026-11-14T11:27:00"},
        {"candleEndTime": "2026-11-14T11:26:00+00:00"},
        {"id": ""},
        {"clientOrderId": ""},
    ],
)
def test_order_parser_rejects_malformed_or_wrong_context_events(change: dict[str, Any]) -> None:
    from ebinex_sdk.services._order_wire import parse_order_event

    with pytest.raises(TransportError) as caught:
        parse_order_event(
            json.dumps(record(**change)),
            destination="/user/topic/execute",
            account_id="synthetic-account",
        )
    assert "private-canary" not in str(caught.value)


@pytest.mark.parametrize(
    "body,destination",
    [
        (
            {"event": "order_creation_error", "payload": {"resultStatus": "UNKNOWN"}},
            "/user/topic/execute",
        ),
        ({"data": {"event": "ticker", "payload": {}}}, "/user/topic/TEST"),
        (record(), "/user/topic/REAL"),
    ],
)
def test_order_parser_does_not_invent_rejections_or_accept_foreign_destinations(
    body: dict[str, Any], destination: str
) -> None:
    from ebinex_sdk.services._order_wire import parse_order_event

    assert (
        parse_order_event(json.dumps(body), destination=destination, account_id="synthetic-account")
        is None
    )


def test_order_parser_preserves_missing_schedule_for_explicit_execution_diagnosis() -> None:
    from ebinex_sdk.services._order_wire import parse_order_event

    order = parse_order_event(
        json.dumps(record(candleStartTime=None, candleEndTime=None)),
        destination="/user/topic/execute",
        account_id="synthetic-account",
    )
    assert order is not None and order.accepted_entry_at is None and order.accepted_duration is None
