"""Find private documentary values without including those values in diagnostics.

This is a bounded offline guard for known fields and protocol locations, not a
general detector of every possible secret or personally identifying value.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import parse_qsl, unquote, urlsplit

from pydantic import JsonValue

from tools.protocol_catalog_models import (
    ApplicationEvent,
    Catalog,
    Entry,
    HttpContract,
    ProjectionFixture,
    RealtimeContract,
    Source,
)

_PLACEHOLDER = re.compile(r"^(?:\[[A-Z_ -]+\]|<[^<>]+>|\{[^{}]+\})$")
_ALIAS = re.compile(
    r"^(?:account|order|client-order|subscription|session|nonce|receipt|user|demo)"
    r"[-_][a-z][a-z0-9_-]*$",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_URL = re.compile(r"(?:https?|wss?)://[^\s\"<>]+")
_BEARER_VALUE = re.compile(r"\bBearer\s+([A-Za-z0-9._~+/=-]{12,})", re.IGNORECASE)
_SECRET_HEADER_VALUE = re.compile(
    r"(?:^|[\s;])(?:Cookie|Set-Cookie|X-API-Key|Authorization)\s*:\s*([^\r\n]+)",
    re.IGNORECASE,
)
_SENSITIVE_KEYS = {
    "password",
    "passwd",
    "authorization",
    "accesstoken",
    "refreshtoken",
    "token",
    "cookie",
    "setcookie",
    "email",
    "ip",
    "ipaddress",
    "interactionproof",
    "proof",
    "nonce",
    "secret",
    "captchacode",
    "code2fa",
    "signature",
    "apikey",
    "receipt",
    "xapikey",
}
_IDENTIFIER_KEYS = {
    "accountid",
    "orderid",
    "clientorderid",
    "userid",
    "sessionid",
    "subscriptionid",
    "brokerorderid",
    "messageid",
}
_URL_SECRET_KEYS = (
    _SENSITIVE_KEYS
    | _IDENTIFIER_KEYS
    | {
        "auth",
        "key",
        "code",
        "credential",
        "xamzsignature",
        "xamzcredential",
        "xamzsecuritytoken",
    }
)
# "value" is the catalog's documentary extension for a sanitized example.
_CONCRETE_SCHEMA_FIELDS = {"const", "default", "enum", "examples", "example", "value"}
_SCHEMA_MARKERS = _CONCRETE_SCHEMA_FIELDS | {
    "type",
    "$ref",
    "properties",
    "items",
    "allOf",
    "anyOf",
    "oneOf",
    "not",
}
_SCHEMA_TYPES = {"null", "boolean", "object", "array", "number", "integer", "string"}
_SCHEMA_MAP_FIELDS = {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"}
_SCHEMA_LIST_FIELDS = {"allOf", "anyOf", "oneOf", "prefixItems"}
_SCHEMA_CHILD_FIELDS = {
    "items",
    "additionalItems",
    "contains",
    "additionalProperties",
    "unevaluatedProperties",
    "unevaluatedItems",
    "propertyNames",
    "contentSchema",
    "not",
    "if",
    "then",
    "else",
}
_SCHEMA_FIELDS = (
    _SCHEMA_MARKERS
    | _SCHEMA_MAP_FIELDS
    | _SCHEMA_LIST_FIELDS
    | _SCHEMA_CHILD_FIELDS
    | {
        "$schema",
        "$id",
        "$anchor",
        "$dynamicRef",
        "$dynamicAnchor",
        "$vocabulary",
        "$comment",
        "title",
        "description",
        "format",
        "readOnly",
        "writeOnly",
        "deprecated",
        "contentEncoding",
        "contentMediaType",
        "required",
        "dependentRequired",
        "minProperties",
        "maxProperties",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minContains",
        "maxContains",
        "minLength",
        "maxLength",
        "pattern",
        "multipleOf",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
    }
)
_SAFE_FIELDS = {
    name
    for model in (
        Catalog,
        Source,
        Entry,
        HttpContract,
        RealtimeContract,
        ApplicationEvent,
        ProjectionFixture,
    )
    for name in model.model_fields
} | {
    "topic",
    "statement",
    "provenance",
    "source_ids",
    "validation_layer",
    "material",
    "resolution",
    "method",
    "contract_ids",
    "gap",
    "dimensions",
    "environment",
    "mode",
    "status",
    "question",
    "affected_ids",
    "resolution_criterion",
    "blocks_readiness",
    "symbol",
    "market_status",
    "mode_status",
    "eligible",
    "timeframes",
    "payout",
    "doji_rule",
    "family",
    "classification",
    "notes",
    "rule_type",
    "details",
}
_PRIVATE_ROUTE = re.compile(
    r"/(orders|accounts|users|sessions)/"
    r"(\{[^{}]+\}|<[^<>]+>|\[[A-Z_ -]+\]|[^/\s?#\"<>]+)"
)
_PUBLIC_ROUTE_ACTIONS = {
    "orders": {"availableSymbols", "getBrokerTimestamp"},
    "users": {"listAccounts", "favoritesSymbols"},
}
_NOTIFICATION_ACCOUNT = re.compile(r"/topic/notifications:([^:\s/?#]+)")
_ROUTE_PARAMETER = re.compile(r":[A-Za-z_][A-Za-z0-9_]*")
_STOMP_ESCAPES = {"c": ":", "n": "\n", "r": "\r", "\\": "\\"}


def _normalized_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _placeholder(value: JsonValue) -> bool:
    return isinstance(value, str) and bool(_PLACEHOLDER.fullmatch(value) or _ALIAS.fullmatch(value))


def _safe_value(value: JsonValue, key: str = "") -> bool:
    if value is None or _placeholder(value):
        return True
    return (
        key == "authorization"
        and isinstance(value, str)
        and value.lower().startswith("bearer ")
        and _placeholder(value[7:].strip())
    )


def _schema(value: JsonValue) -> bool:
    return (
        isinstance(value, dict)
        and bool(_SCHEMA_MARKERS & value.keys())
        and _schema_structure(value)
    )


def _schema_structure(value: JsonValue) -> bool:
    """Recognize documented schema structure, without exempting mixed data objects."""
    if isinstance(value, bool):
        return True
    if not isinstance(value, dict) or value.keys() - _SCHEMA_FIELDS:
        return False
    if "type" in value:
        schema_type = value["type"]
        types = schema_type if isinstance(schema_type, list) else [schema_type]
        if not types or any(
            not isinstance(item, str) or item not in _SCHEMA_TYPES for item in types
        ):
            return False
    for key, child in value.items():
        if key in _SCHEMA_MAP_FIELDS:
            if not isinstance(child, dict) or not all(
                _schema_structure(item) for item in child.values()
            ):
                return False
        elif key in _SCHEMA_LIST_FIELDS:
            if not isinstance(child, list) or not all(_schema_structure(item) for item in child):
                return False
        elif key in _SCHEMA_CHILD_FIELDS and not _schema_structure(child):
            return False
    return True


def _decoded(value: str) -> str:
    # URL encoding can wrap STOMP escapes; decode each protocol layer once.
    return re.sub(r"\\([cnr\\])", lambda match: _STOMP_ESCAPES[match.group(1)], unquote(value))


def _private_location(value: str) -> bool:
    for match in _NOTIFICATION_ACCOUNT.finditer(value):
        if not _placeholder(match.group(1)):
            return True
    for match in _PRIVATE_ROUTE.finditer(value):
        family, slot = match.groups()
        if slot in _PUBLIC_ROUTE_ACTIONS.get(family, set()):
            continue
        if not _placeholder(slot) and not _ROUTE_PARAMETER.fullmatch(slot):
            return True
    return False


def _contains_address(value: str) -> bool:
    for candidate in re.findall(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])", value):
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            continue
        return True
    for candidate in re.findall(r"(?<![\w:])[0-9a-fA-F]*:[0-9a-fA-F:]+(?![\w:])", value):
        try:
            ipaddress.IPv6Address(candidate)
        except ValueError:
            continue
        return True
    return False


def _url_codes(value: str) -> set[str]:
    codes: set[str] = set()
    for match in _URL.finditer(value):
        try:
            url = urlsplit(match.group())
            if url.username or url.password:
                codes.add("sensitive-value")
            for name, parameter in parse_qsl(
                url.query + "&" + url.fragment, keep_blank_values=True
            ):
                if (
                    _normalized_key(name) in _URL_SECRET_KEYS
                    and parameter
                    and not _placeholder(parameter)
                ):
                    codes.add("sensitive-value")
        except ValueError:
            codes.add("url-invalid")
    return codes


def _string_codes(value: str) -> set[str]:
    decoded = _decoded(value)
    codes = _url_codes(value) | _url_codes(decoded)
    if (
        _EMAIL.search(decoded)
        or _JWT.search(decoded)
        or _UUID.search(decoded)
        or _contains_address(decoded)
        or _private_location(decoded)
        or any(not _placeholder(match.group(1)) for match in _BEARER_VALUE.finditer(decoded))
        or any(
            not _safe_value(match.group(1).strip(), "authorization")
            for match in _SECRET_HEADER_VALUE.finditer(decoded)
        )
    ):
        codes.add("sensitive-value")
    return codes


def _pair_name(value: dict[str, JsonValue]) -> str:
    # Header collections may use name/value records rather than a mapping.
    for key, name in value.items():
        if _normalized_key(key) == "name" and isinstance(name, str):
            normalized = _normalized_key(name)
            if normalized in _SENSITIVE_KEYS | _IDENTIFIER_KEYS:
                return normalized
    return ""


class _Scanner:
    def __init__(self, public_ids: frozenset[str]) -> None:
        self.public_ids = public_ids
        self.findings: list[tuple[str, str]] = []

    def _public_id(self, value: JsonValue, path: str, key: str) -> bool:
        return (
            key == "id"
            and isinstance(value, str)
            and (
                value in self.public_ids
                or (bool(re.fullmatch(r"[a-z][a-z0-9._-]*", value)) and ".fixture" not in path)
            )
        )

    def visit(
        self,
        value: JsonValue,
        path: str,
        key: str = "",
        *,
        schema_key: str = "",
        concrete_key: str = "",
    ) -> None:
        normalized = _normalized_key(key)
        private_key = (
            normalized if normalized in _SENSITIVE_KEYS | _IDENTIFIER_KEYS | {"id"} else ""
        )
        if concrete_key:
            # Concrete examples are data even if an object happens to contain "type".
            if not isinstance(value, dict | list) and not _safe_value(value, concrete_key):
                if not self._public_id(value, path, concrete_key):
                    self.findings.append((path, "sensitive-value"))
        elif private_key and not _safe_value(value, private_key) and not _schema(value):
            if not self._public_id(value, path, private_key):
                self.findings.append((path, "sensitive-value"))
        context = schema_key or private_key
        if isinstance(value, dict):
            self._mapping(value, path, context, concrete_key)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                self.visit(
                    child,
                    f"{path}[{index}]",
                    schema_key=context,
                    concrete_key=concrete_key,
                )
        elif isinstance(value, str):
            self.findings.extend((path, code) for code in sorted(_string_codes(value)))

    def _mapping(
        self, value: dict[str, JsonValue], path: str, schema_key: str, concrete_key: str
    ) -> None:
        pair_name = _pair_name(value)
        for index, (key, child) in enumerate(value.items()):
            # Arbitrary dictionary keys are scanned but cannot enter printed paths.
            self.visit(key, f"{path}[{index}].<key>")
            child_path = f"{path}.{key}" if key in _SAFE_FIELDS else f"{path}[{index}]"
            child_key = pair_name if pair_name and _normalized_key(key) == "value" else key
            child_concrete = concrete_key or (schema_key if key in _CONCRETE_SCHEMA_FIELDS else "")
            self.visit(
                child,
                child_path,
                child_key,
                schema_key=schema_key,
                concrete_key=child_concrete,
            )


def find_sensitive(
    value: JsonValue,
    path: str,
    *,
    key: str = "",
    public_ids: frozenset[str] = frozenset(),
) -> tuple[tuple[str, str], ...]:
    """Return deduplicated safe paths and fixed codes; never return input values."""
    scanner = _Scanner(public_ids)
    scanner.visit(value, path, key)
    return tuple(dict.fromkeys(scanner.findings))
