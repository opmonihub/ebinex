"""Sanitization boundaries use fictitious values and never require network access."""

import pytest
from pydantic import JsonValue

from tools.protocol_sanitization import find_sensitive


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "string", "const": "fictitious-canary"},
        {"type": "string", "default": "fictitious-canary"},
        {"type": "string", "enum": ["[REDACTED]", "fictitious-canary"]},
        {"type": "string", "examples": ["fictitious-canary"]},
        {"$ref": "#/$defs/token", "default": "fictitious-canary"},
        {"type": "object", "default": {"nested": {"value": "fictitious-canary"}}},
        {
            "type": "object",
            "properties": {"nested": {"type": "string", "const": "fictitious-canary"}},
        },
        {"type": "array", "items": {"type": "string", "examples": ["fictitious-canary"]}},
    ],
)
def test_sensitive_schema_concrete_values_are_rejected(schema: JsonValue) -> None:
    issues = find_sensitive({"token": schema}, "catalog.fixture")

    assert "sensitive-value" in {code for _, code in issues}
    assert "fictitious-canary" not in repr(issues)


@pytest.mark.parametrize(
    "value",
    [
        {"token": {"type": "Bearer", "value": "fictitious-review-canary"}},
        {"token": {"type": "string", "value": "fictitious-review-canary"}},
        {
            "token": {
                "type": "object",
                "properties": {"nested": {"type": "string", "value": "fictitious-review-canary"}},
            }
        },
    ],
)
def test_data_objects_cannot_claim_the_schema_exemption(value: JsonValue) -> None:
    issues = find_sensitive(value, "catalog.fixture")

    assert "sensitive-value" in {code for _, code in issues}
    assert "fictitious-review-canary" not in repr(issues)


@pytest.mark.parametrize(
    "url",
    [
        "https%3A%2F%2Fexample.invalid%2Fws%3Ftoken%3Dfictitious-review-canary",
        "https%3A%2F%2Fexample.invalid%2Fws%23access_token%3Dfictitious-review-canary",
        "https%3A%2F%2Ffictitious-user%3Afictitious-review-canary%40example.invalid%2Fws",
    ],
)
def test_fully_encoded_urls_are_inspected_for_private_values(url: str) -> None:
    issues = find_sensitive({"url": url}, "catalog.fixture")

    assert "sensitive-value" in {code for _, code in issues}
    assert "fictitious-review-canary" not in repr(issues)


@pytest.mark.parametrize("name", ["Cookie", "cOoKiE", "Set-Cookie", "Authorization", "X-API-Key"])
def test_header_name_value_pairs_preserve_the_header_sensitivity(name: str) -> None:
    issues = find_sensitive(
        {"headers": [{"name": name, "value": "fictitious-canary"}]}, "catalog.fixture"
    )

    assert "sensitive-value" in {code for _, code in issues}
    assert "fictitious-canary" not in repr(issues)


def test_header_pair_field_names_are_case_insensitive() -> None:
    assert find_sensitive(
        {"headers": [{"NAME": "X-API-Key", "VALUE": "fictitious-canary"}]}, "catalog.fixture"
    )


@pytest.mark.parametrize(
    "destination",
    [
        "/topic/notifications:1234567890:TEST",
        r"/topic/notifications\c1234567890\cTEST",
        "/topic/notifications%3A%31%32%33%34%35%36%37%38%39%30%3ATEST",
        "/topic/notifications:original-account-value:TEST",
        "https://example.invalid/orders/%31%32%33%34%35%36%37%38%39%30",
        "/orders/%31%32%33%34%35%36%37%38%39%30/cancel",
        "/accounts/1234567890/balance",
        "/orders/original-order-value/cancel",
    ],
)
def test_known_private_destination_slots_require_aliases_or_placeholders(destination: str) -> None:
    issues = find_sensitive({"destination": destination}, "catalog.fixture")

    assert issues == (("catalog.fixture.destination", "sensitive-value"),)


@pytest.mark.parametrize(
    "value",
    [
        {"token": {"type": "string", "description": "Token field"}},
        {"token": {"type": "string", "value": "[REDACTED]"}},
        {"headers": {"Authorization": {"type": "string", "value": "[REDACTED]"}}},
        {"token": {"type": "string", "const": "[REDACTED]", "default": "{token}"}},
        {"token": {"type": "string", "enum": ["{token}", "[REDACTED]"]}},
        {"token": {"type": "object", "default": {"nested": {"value": "{token}"}}}},
        {"token": {"type": ["string", "null"], "minLength": 1}},
        {"token": {"allOf": [{"type": "string"}, {"minLength": 1}]}},
        {"token": {"type": "object", "properties": {"nested": {"type": "string"}}}},
        {"token": {"$ref": "#/$defs/token", "$defs": {"token": {"type": "string"}}}},
        {"headers": [{"name": "Authorization", "value": "Bearer [REDACTED]"}]},
        {"headers": [{"name": "Cookie", "value": "[REDACTED]"}]},
        {"field_names": ["token", "Cookie", "Authorization", "accountId", "X-API-Key"]},
        {"destination": "/topic/notifications:{accountId}:TEST"},
        {"destination": r"/topic/notifications\caccount-demo-a\cTEST"},
        {"destination": "/topic/graph:BTCUSDX:M1"},
        {"destination": "/topic/book:TEST:BTCUSDX:M1"},
        {"path": "/orders/{orderId}/cancel"},
        {"path": "/orders/:orderId/cancel"},
        {"path": "/orders/order-demo-a/cancel"},
        {"path": "/orders/availableSymbols"},
        {"path": "/orders/getBrokerTimestamp"},
        {"path": "/users/listAccounts"},
        {"path": "/users/favoritesSymbols"},
        {"url": "https://example.invalid/ws?token={token}"},
        {"url": "https%3A%2F%2Fexample.invalid%2Fws%3Ftoken%3D%7Btoken%7D"},
        {"locator": "https://example.invalid/main.0123456789abcdef.js"},
        {"content_hash": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"},
    ],
)
def test_documentary_structure_public_symbols_and_sanitized_values_remain_valid(
    value: JsonValue,
) -> None:
    assert find_sensitive(value, "catalog.fixture") == ()


def test_public_documentary_ids_are_allowed_only_in_id_fields() -> None:
    public_ids = frozenset({"http-assets"})

    assert find_sensitive({"id": "http-assets"}, "catalog.fixture", public_ids=public_ids) == ()
    assert find_sensitive({"accountId": "http-assets"}, "catalog.fixture", public_ids=public_ids)
    assert find_sensitive(
        {"destination": "/topic/notifications:http-assets:TEST"},
        "catalog.fixture",
        public_ids=public_ids,
    )


@pytest.mark.parametrize(
    "value",
    [
        {"email": "person@example.invalid"},
        {"statement": "IPv4 192.0.2.44"},
        {"statement": "IPv6 2001:db8::1"},
        {"statement": "550e8400-e29b-41d4-a716-446655440000"},
        {"statement": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmaWN0aXRpb3VzIn0.signaturevalue"},
        {"statement": "Authorization: Bearer fictitious-header-canary"},
        {"statement": "Cookie: session=fictitious-cookie-canary"},
        {"url": "https://fictitious-user:fictitious-password@example.invalid"},
        {"url": "https://example.invalid/ws?token=fictitious-query-canary"},
        {"url": "https://example.invalid/ws#X-Amz-Signature=fictitious-signature-canary"},
        {"brokerOrderId": "9876543210"},
        {"message-id": "fictitious-message-canary"},
    ],
)
def test_existing_sensitive_value_guardrails_remain_active(value: JsonValue) -> None:
    assert "sensitive-value" in {code for _, code in find_sensitive(value, "catalog.fixture")}


def test_arbitrary_keys_are_inspected_without_appearing_in_diagnostic_paths() -> None:
    value: JsonValue = {"person@example.invalid": {"token": "fictitious-canary"}}

    issues = find_sensitive(value, "catalog.fixture")

    assert issues
    assert all(path.startswith("catalog.fixture[") for path, _ in issues)
    assert "person@example.invalid" not in repr(issues)
    assert "fictitious-canary" not in repr(issues)
