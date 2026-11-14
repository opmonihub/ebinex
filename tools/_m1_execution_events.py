"""Diagnostic projections from the existing realtime reader; never decide rejection/retry."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from typing import Any

from ebinex_sdk._realtime import RealtimeSupervisor, ReceivedEvent

_DESTINATIONS = {"/user/topic/execute": "execute", "/user/topic/TEST": "test_updates"}
_STATUSES = {"PENDING", "OPEN", "WIN", "LOSE", "REFUNDED", "CANCELED"}
_ERROR_EVENTS = {"error", "order_error", "order_creation_error", "order_create_error"}
_MESSAGE_FIELDS = (
    "message",
    "msg",
    "error",
    "errorMessage",
    "description",
    "detail",
    "text",
    "reason",
    "code",
    "errorCode",
    "errorType",
    "type",
    "data",
    "payload",
)


def _value_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    return "number"


def project_event(event: ReceivedEvent, position: Callable[[str], int | None]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "channel": _DESTINATIONS.get(event.destination, "other"),
        "kind": "other_event",
        "position": None,
        "reason_category": "unclassified",
        "status": None,
        "has_error_field": False,
        "has_message": False,
        "http_error_code": None,
        "envelope_shape": {},
    }
    if len(event.body) > 65536:
        return {**result, "kind": "oversized_event"}
    try:
        root = json.loads(event.body)
    except (ValueError, RecursionError):
        return {**result, "kind": "invalid_json"}
    if not isinstance(root, dict):
        return result
    result["envelope_shape"] = {
        key: _value_type(root[key]) for key in ("event", *_MESSAGE_FIELDS) if key in root
    }
    nodes = [root]
    # Traverse only known envelope fields, with a strict depth/node bound.
    for _ in range(3):
        children = [
            value
            for node in nodes
            for key in ("data", "payload", "error")
            if isinstance((value := node.get(key)), dict)
        ]
        for child in children:
            if not any(child is node for node in nodes):
                nodes.append(child)
        if len(nodes) >= 16:
            nodes = nodes[:16]
            break
    texts = []
    error_event = False
    for node in nodes:
        identity = node.get("clientOrderId")
        if isinstance(identity, str):
            resolved = position(identity)
            if resolved is not None:
                result["position"] = resolved
        status = node.get("status")
        if isinstance(status, str) and status in _STATUSES:
            result.update(kind="order_event", status=status)
        name = node.get("event")
        if isinstance(name, str) and name in _ERROR_EVENTS:
            error_event = True
        if "error" in node:
            result["has_error_field"] = True
        for key in _MESSAGE_FIELDS:
            text = node.get(key)
            if isinstance(text, str) and len(text) <= 2048:
                texts.append(text.casefold().replace("_", " ").replace("-", " "))
                result["has_message"] = True
            if key in ("code", "errorCode") and type(text) is int and 400 <= text <= 599:
                result["http_error_code"] = text
            if (
                key in ("code", "errorCode")
                and isinstance(text, str)
                and len(text) == 3
                and text.isascii()
                and text.isdecimal()
                and 400 <= int(text) <= 599
            ):
                result["http_error_code"] = int(text)
    if error_event:
        result["kind"] = "error_event"
    combined = " ".join(texts)
    for category, fragments in (
        ("rate_limit_hint", ("too many", "rate limit", "throttl", "muitas requisi", "frequência")),
        (
            "concurrency_hint",
            (
                "another order",
                "simultaneous",
                "concurrent",
                "in progress",
                "processing order",
                "em andamento",
                "em processamento",
            ),
        ),
        ("duplicate_hint", ("duplicat", "already exists", "já existe")),
        ("balance_hint", ("insufficient", "not enough balance", "saldo insuficiente")),
        ("price_hint", ("invalid price", "price changed", "preço inválido", "cotação")),
        ("timing_hint", ("expired", "deadline", "too late", "interval", "aguarde")),
    ):
        if any(fragment in combined for fragment in fragments):
            result["reason_category"] = category
            break
    if result["http_error_code"] == 429:
        result["reason_category"] = "rate_limit_hint"
    return result


class ExecutionEventObserver:
    """Wrap fanout in the single reader, retaining only bounded sanitized projections."""

    def __init__(
        self,
        supervisor: RealtimeSupervisor,
        position: Callable[[str], int | None],
        *,
        capacity: int = 256,
    ) -> None:
        self.supervisor, self.position = supervisor, position
        self.capacity = capacity
        self.overflow = 0
        self._events: deque[dict[str, Any]] = deque()
        self._previous: Callable[[ReceivedEvent], bool] | None = None
        self._installed = self._handle
        self._active = False

    def start(self) -> None:
        if self._active:
            return
        self._previous = self.supervisor.order_handler
        self.supervisor.order_handler = self._installed
        self._active = True

    def _handle(self, event: ReceivedEvent) -> bool:
        if event.destination in _DESTINATIONS:
            projection = project_event(event, self.position)
            if len(self._events) >= self.capacity:
                self.overflow += 1
            else:
                self._events.append(projection)
        return self._previous(event) if self._previous is not None else False

    def drain(self) -> list[dict[str, Any]]:
        result = list(self._events)
        self._events.clear()
        return result

    def close(self) -> None:
        if self._active and self.supervisor.order_handler is self._installed:
            self.supervisor.order_handler = self._previous
        self._active = False
