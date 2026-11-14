"""Synthetic execution event diagnostics: no payloads or private identifiers in output."""

import json
from types import SimpleNamespace

from ebinex_sdk._realtime import ReceivedEvent
from tools._m1_execution_events import ExecutionEventObserver, project_event


def event(body: object, destination: str = "/user/topic/execute") -> ReceivedEvent:
    return ReceivedEvent(destination, json.dumps(body), 1)


def test_error_projection_classifies_without_exposing_values() -> None:
    value = event(
        {
            "event": "order_creation_error",
            "clientOrderId": "synthetic-private-id",
            "message": "Too many requests for synthetic@example.invalid; token=secret",
            "password": "synthetic-password",
            "code": 429,
        }
    )
    result = project_event(
        value, lambda identity: 3 if identity == "synthetic-private-id" else None
    )
    encoded = json.dumps(result)
    assert result["kind"] == "error_event"
    assert result["reason_category"] == "rate_limit_hint"
    assert result["http_error_code"] == 429
    assert result["position"] == 3
    for private in ("synthetic-private-id", "example.invalid", "secret", "synthetic-password"):
        assert private not in encoded


def test_nested_order_and_uncorrelated_events_have_fixed_projections() -> None:
    value = event(
        {
            "data": {
                "event": "single_user_order",
                "payload": {
                    "clientOrderId": "synthetic-id",
                    "status": "WIN",
                    "id": "synthetic-broker-id",
                },
            }
        },
        "/user/topic/TEST",
    )
    result = project_event(value, lambda identity: 1)
    assert result["kind"] == "order_event"
    assert result["status"] == "WIN"
    assert result["position"] == 1
    unknown = project_event(
        event({"event": "synthetic-secret-event", "message": "private"}), lambda identity: None
    )
    assert unknown["kind"] == "other_event"
    assert unknown["position"] is None
    assert "private" not in json.dumps(unknown)


def test_unknown_error_never_invents_rejection_or_logs_free_text() -> None:
    result = project_event(
        event({"event": "order_creation_error", "message": "private failure"}),
        lambda identity: None,
    )
    assert result["reason_category"] == "unclassified"
    assert "REJECTED" not in json.dumps(result)


def test_error_string_envelope_and_alternate_fields_are_sanitized() -> None:
    for body in (
        {"event": "error", "data": "Another order is in progress; token=synthetic-secret"},
        {"event": "error", "payload": {"msg": "concurrent_order synthetic-private-id"}},
    ):
        result = project_event(event(body), lambda identity: None)
        assert result["reason_category"] == "concurrency_hint"
        assert result["has_message"] is True
        assert result["envelope_shape"]["event"] == "string"
        encoded = json.dumps(result)
        assert "synthetic" not in encoded
        assert "REJECTED" not in encoded


def test_envelope_shape_never_includes_unrecognized_field_names() -> None:
    result = project_event(
        event({"event": "error", "synthetic-private-key": "secret", "data": {"message": None}}),
        lambda identity: None,
    )
    assert result["envelope_shape"] == {"event": "string", "data": "object"}
    assert "synthetic" not in json.dumps(result)


def test_numeric_payload_is_not_assumed_to_be_http_status() -> None:
    result = project_event(event({"event": "error", "data": 429}), lambda identity: None)
    assert result["http_error_code"] is None
    assert result["reason_category"] == "unclassified"


def test_error_envelope_remains_error_when_it_echoes_a_pending_order() -> None:
    result = project_event(
        event({"event": "order_creation_error", "code": "429", "payload": {"status": "PENDING"}}),
        lambda identity: None,
    )
    assert result["kind"] == "error_event"
    assert result["http_error_code"] == 429


def test_observer_keeps_original_dispatch_and_restores_it_on_close() -> None:
    received = []

    def original(value):
        received.append(value)
        return True

    supervisor = SimpleNamespace(order_handler=original)
    observer = ExecutionEventObserver(supervisor, lambda identity: None)
    observer.start()
    value = event({"event": "order_creation_error"})
    assert supervisor.order_handler(value) is True
    assert received == [value]
    assert observer.drain()[0]["kind"] == "error_event"
    observer.close()
    assert supervisor.order_handler is original


def test_observer_overflow_is_explicit_and_bounded() -> None:
    supervisor = SimpleNamespace(order_handler=lambda value: False)
    observer = ExecutionEventObserver(supervisor, lambda identity: None, capacity=2)
    observer.start()
    for _ in range(5):
        supervisor.order_handler(event({"event": "order_creation_error"}))
    assert observer.overflow == 3
    assert len(observer.drain()) == 2
    observer.close()
